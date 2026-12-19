"""dbt Dojo engine: a small dbt look-alike that runs in the browser (Pyodide) or in CPython.

What it does, in dbt terms:
  * reads a project from a dict of files (models/*.sql, macros/*.sql, *.yml, seeds/*.csv, tests/*.sql)
  * renders models with Jinja and a dbt-like context: ref, source, config, var, this,
    is_incremental, target, adapter.dispatch, run_query, dbt_utils.*, return, log ...
  * builds the DAG from ref()/source() and runs it in order
  * you write SQL Server (T-SQL); sqlglot translates it so DuckDB can execute it,
    with fixes for T-SQL habits (TOP, + for strings, integer division, BIT, APPLY,
    case-insensitive comparisons ...)
  * materializations: view, table, incremental (append / unique_key), ephemeral
  * seeds, generic tests (unique, not_null, accepted_values, relationships, custom
    {% test %} blocks) and singular tests
  * lint rules for things SQL Server rejects but DuckDB would accept
  * an exercise checker that compares your model with a reference solution

It is a simulator: the point is to learn dbt, not to replace it.
"""
from __future__ import annotations

import base64
import datetime
import decimal
import hashlib
import io
import json
import os
import re
import tempfile
import time
import traceback
import zipfile
from collections import Counter

import duckdb
import jinja2
import sqlglot
import yaml
from sqlglot import exp

DATABASE = "dojo"
TARGET = {
    "name": "dev",
    "schema": "dbo",
    "database": DATABASE,
    "type": "sqlserver",
    "threads": 1,
    "profile_name": "dojo",
}
ENV_VARS = {"DBT_ENV": "dev"}


# --------------------------------------------------------------------------- errors


class DojoError(Exception):
    """An error to show the learner. kind: compile | sql | tsql | config | dag."""

    def __init__(self, message, kind="compile", path=None, line=None, hint=None):
        super().__init__(message)
        self.message = message
        self.kind = kind
        self.path = path
        self.line = line
        self.hint = hint

    def to_dict(self):
        return {"message": self.message, "kind": self.kind, "path": self.path,
                "line": self.line, "hint": self.hint}


class MacroReturn(Exception):
    def __init__(self, value):
        self.value = value


# --------------------------------------------------------------------------- relations


def quote(name):
    return '"' + str(name).replace('"', '""') + '"'


class Relation:
    def __init__(self, database, schema, identifier, kind="table"):
        self.database = database
        self.schema = schema
        self.identifier = identifier
        self.type = kind

    @property
    def name(self):
        return self.identifier

    @property
    def table(self):
        return self.identifier

    def render(self):
        return ".".join(quote(p) for p in (self.database, self.schema, self.identifier) if p)

    def short(self):
        return f"{self.schema}.{self.identifier}"

    def include(self, database=True, schema=True, identifier=True):
        return Relation(self.database if database else None, self.schema if schema else None,
                        self.identifier if identifier else None, self.type)

    def __str__(self):
        return self.render()

    def __html__(self):
        return self.render()

    def __repr__(self):
        return f"<Relation {self.render()}>"


class Column:
    def __init__(self, name, data_type):
        self.name = name
        self.column = name
        self.data_type = data_type
        self.dtype = data_type

    @property
    def quoted(self):
        return quote(self.name)

    def __repr__(self):
        return f"<Column {self.name} ({self.data_type})>"


class AgateColumn:
    def __init__(self, name, values):
        self.name = name
        self._values = values

    def values(self):
        return list(self._values)


class AgateTable:
    """Just enough of dbt's agate table for run_query() results."""

    def __init__(self, names, rows):
        self.column_names = list(names)
        self.rows = [tuple(r) for r in rows]
        self.columns = [AgateColumn(n, [r[i] for r in self.rows]) for i, n in enumerate(names)]

    def __iter__(self):
        return iter(self.rows)

    def __len__(self):
        return len(self.rows)

    def print_table(self, *a, **k):
        return None


# --------------------------------------------------------------------------- built-in macros

BUILTIN_MACROS = r"""
{% macro test_unique(model, column_name) %}
select
    {{ column_name }} as unique_field,
    count(*) as n_records
from {{ model }}
where {{ column_name }} is not null
group by {{ column_name }}
having count(*) > 1
{% endmacro %}

{% macro test_not_null(model, column_name) %}
select {{ column_name }}
from {{ model }}
where {{ column_name }} is null
{% endmacro %}

{% macro test_accepted_values(model, column_name, values, quote=True) %}
with all_values as (
    select {{ column_name }} as value_field, count(*) as n_records
    from {{ model }}
    group by {{ column_name }}
)
select *
from all_values
where value_field not in (
    {% for v in values -%}
    {% if quote %}'{{ v }}'{% else %}{{ v }}{% endif %}{{ ", " if not loop.last }}
    {%- endfor %}
)
{% endmacro %}

{% macro test_relationships(model, column_name, to, field) %}
with child as (
    select {{ column_name }} as from_field
    from {{ model }}
    where {{ column_name }} is not null
),
parent as (
    select {{ field }} as to_field
    from {{ to }}
)
select from_field
from child
left join parent on child.from_field = parent.to_field
where parent.to_field is null
{% endmacro %}

{% macro dbt_utils__generate_surrogate_key(field_list) -%}
lower(convert(varchar(32), hashbytes('md5', concat(
    {%- for f in field_list %}
    coalesce(cast({{ f }} as varchar(max)), '_dbt_utils_surrogate_key_null_'){{ ", '-'," if not loop.last }}
    {%- endfor %}
)), 2))
{%- endmacro %}

{% macro dbt_utils__star(from, except=[], relation_alias=none, prefix='', suffix='') -%}
{%- set cols = adapter.get_columns_in_relation(from) -%}
{%- set skip = except | map('lower') | list -%}
{%- if not cols -%}*{%- else -%}
{%- for col in cols if col.name | lower not in skip -%}
{%- if relation_alias %}{{ relation_alias }}.{% endif %}{{ col.name }}{% if prefix or suffix %} as {{ prefix }}{{ col.name }}{{ suffix }}{% endif %}{{ ",\n    " if not loop.last }}
{%- endfor -%}
{%- endif -%}
{%- endmacro %}

{% macro dbt_utils__get_column_values(table, column, order_by='count(*) desc', max_records=none, default=none) -%}
{%- if not execute -%}{{ return(default or []) }}{%- endif -%}
{%- set sql -%}
select {% if max_records %}top {{ max_records }} {% endif %}{{ column }} as value
from {{ table }}
group by {{ column }}
order by {{ order_by }}
{%- endset -%}
{%- set result = run_query(sql) -%}
{{ return(result.columns[0].values()) }}
{%- endmacro %}

{% macro dbt_utils__test_unique_combination_of_columns(model, combination_of_columns) %}
select {{ combination_of_columns | join(', ') }}, count(*) as n_records
from {{ model }}
group by {{ combination_of_columns | join(', ') }}
having count(*) > 1
{% endmacro %}

{% macro dbt_utils__test_expression_is_true(model, expression, column_name=none) %}
select *
from {{ model }}
where not ({% if column_name %}{{ column_name }} {% endif %}{{ expression }})
{% endmacro %}

{% macro dbt__current_timestamp() -%}getdate(){%- endmacro %}
{% macro dbt__dateadd(datepart, interval, from_date_or_timestamp) -%}
dateadd({{ datepart }}, {{ interval }}, {{ from_date_or_timestamp }})
{%- endmacro %}
{% macro dbt__datediff(first_date, second_date, datepart) -%}
datediff({{ datepart }}, {{ first_date }}, {{ second_date }})
{%- endmacro %}
{% macro dbt__concat(fields) -%}concat({{ fields | join(', ') }}){%- endmacro %}
{% macro dbt__safe_cast(field, type) -%}try_cast({{ field }} as {{ type }}){%- endmacro %}
{% macro dbt__type_string() %}varchar(max){% endmacro %}
{% macro dbt__type_int() %}int{% endmacro %}
{% macro dbt__type_timestamp() %}datetime2(6){% endmacro %}
"""

TEST_BLOCK_RE = re.compile(r"{%(-?)\s*test\s+(\w+)")
END_TEST_RE = re.compile(r"{%(-?)\s*endtest\s*(-?)%}")


def preprocess_macro_source(src):
    """dbt lets you write {% test name(...) %} ... {% endtest %}; Jinja only knows macros."""
    src = TEST_BLOCK_RE.sub(lambda m: "{%" + m.group(1) + " macro test_" + m.group(2), src)
    return END_TEST_RE.sub(lambda m: "{%" + m.group(1) + " endmacro " + m.group(2) + "%}", src)


# --------------------------------------------------------------------------- project


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


class Node:
    def __init__(self, kind, name, path, raw=""):
        self.kind = kind            # model | seed | test | source
        self.name = name
        self.path = path
        self.raw = raw
        self.config = {}
        self.refs = []              # names
        self.sources = []           # (source, table)
        self.depends_on = []        # unique ids
        self.columns = {}
        self.description = ""
        self.tests = []             # for tests: attached info
        self.test_meta = None       # {"test_name", "model", "column", "kwargs"}
        self.unique_id = f"{kind}.{name}"
        self.compiled = None
        self.folders = []

    def to_dict(self):
        return {"id": self.unique_id, "kind": self.kind, "name": self.name, "path": self.path,
                "materialized": self.config.get("materialized"), "depends_on": self.depends_on,
                "tags": self.config.get("tags", [])}


def as_list(x):
    if x is None:
        return []
    if isinstance(x, (list, tuple)):
        return list(x)
    return [x]


class Project:
    def __init__(self, files, vars_override=None, full_refresh=False):
        self.files = {k.lstrip("./"): (v if v is not None else "") for k, v in files.items()}
        self.full_refresh = full_refresh
        self.warnings = []
        try:
            self.cfg = yaml.safe_load(self.files.get("dbt_project.yml", "")) or {}
        except yaml.YAMLError as e:
            raise DojoError(f"dbt_project.yml is not valid YAML: {e}", "config", "dbt_project.yml")
        self.name = self.cfg.get("name", "dojo")
        self.vars = dict(self.cfg.get("vars") or {})
        self.vars.update(vars_override or {})
        self.nodes = {}             # unique_id -> Node
        self.sources = {}           # (source, table) -> Node
        self.macro_files = {}
        self.yml_models = {}        # model name -> props
        self.yml_seeds = {}
        self.yml_path_of = {}
        self._parse_files()

    # -- files
    def _parse_files(self):
        for path, text in sorted(self.files.items()):
            if path.endswith((".yml", ".yaml")) and path != "dbt_project.yml" and not path.startswith("profiles"):
                self._parse_yml(path, text)
        for path, text in sorted(self.files.items()):
            base = os.path.basename(path)
            stem = base.rsplit(".", 1)[0]
            if path.startswith("macros/") and path.endswith(".sql"):
                self.macro_files[path] = text
            elif path.startswith("models/") and path.endswith(".sql"):
                if f"model.{stem}" in self.nodes:
                    raise DojoError(f"Two models are named '{stem}' ({self.nodes['model.' + stem].path} and {path}). "
                                    "dbt model names must be unique.", "config", path)
                n = Node("model", stem, path, text)
                n.folders = path.split("/")[1:-1]
                self.nodes[n.unique_id] = n
            elif path.startswith("seeds/") and path.endswith(".csv"):
                n = Node("seed", stem, path, text)
                n.folders = path.split("/")[1:-1]
                self.nodes[n.unique_id] = n
            elif path.startswith("tests/") and path.endswith(".sql"):
                n = Node("test", stem, path, text)
                n.test_meta = {"singular": True}
                self.nodes[n.unique_id] = n
            elif path.startswith("snapshots/") and path.endswith(".sql"):
                self.warnings.append(f"{path}: snapshots are explained in the lessons but not run by this simulator.")
        for n in list(self.nodes.values()):
            if n.kind in ("model", "seed"):
                n.config = self._folder_config(n)
                props = (self.yml_models if n.kind == "model" else self.yml_seeds).get(n.name)
                if props:
                    n.config.update(props.get("config") or {})
                    n.description = props.get("description") or ""
                    n.columns = {c.get("name"): c for c in props.get("columns") or [] if isinstance(c, dict)}
                n.config.setdefault("materialized", "view" if n.kind == "model" else "seed")

    def _parse_yml(self, path, text):
        try:
            doc = yaml.safe_load(text) or {}
        except yaml.YAMLError as e:
            mark = getattr(e, "problem_mark", None)
            raise DojoError(f"{path} is not valid YAML: {getattr(e, 'problem', e)}", "config", path,
                            (mark.line + 1) if mark else None,
                            "YAML is picky about indentation: use spaces, and line up items under their parent.")
        if not isinstance(doc, dict):
            return
        for src in doc.get("sources") or []:
            if not isinstance(src, dict) or "name" not in src:
                continue
            for t in src.get("tables") or []:
                if isinstance(t, str):
                    t = {"name": t}
                n = Node("source", f"{src['name']}.{t['name']}", path)
                n.unique_id = f"source.{src['name']}.{t['name']}"
                n.config = {"schema": src.get("schema", src["name"]),
                            "database": src.get("database", DATABASE),
                            "identifier": t.get("identifier", t["name"])}
                n.description = t.get("description", "")
                n.columns = {c.get("name"): c for c in t.get("columns") or [] if isinstance(c, dict)}
                n.yml_tests = as_list(t.get("data_tests") or t.get("tests"))
                self.sources[(src["name"], t["name"])] = n
        for m in doc.get("models") or []:
            if isinstance(m, dict) and m.get("name"):
                self.yml_models[m["name"]] = m
                self.yml_path_of[("model", m["name"])] = path
        for s in doc.get("seeds") or []:
            if isinstance(s, dict) and s.get("name"):
                self.yml_seeds[s["name"]] = s
                self.yml_path_of[("seed", s["name"])] = path

    def _folder_config(self, node):
        section = self.cfg.get("models" if node.kind == "model" else "seeds") or {}
        out = {}

        def apply(d):
            for k, v in (d or {}).items():
                if isinstance(k, str) and k.startswith("+"):
                    out[k[1:]] = v

        apply(section)
        # top level may be keyed by project name
        level = section.get(self.name) if isinstance(section.get(self.name), dict) else section
        if level is not section:
            apply(level)
        for folder in node.folders:
            nxt = level.get(folder) if isinstance(level, dict) else None
            if not isinstance(nxt, dict):
                break
            apply(nxt)
            level = nxt
        if isinstance(level, dict) and isinstance(level.get(node.name), dict):
            apply(level[node.name])
        return out

    # -- lookups
    def model(self, name):
        return self.nodes.get(f"model.{name}") or self.nodes.get(f"seed.{name}")

    def node_for_path(self, path):
        for n in self.nodes.values():
            if n.path == path:
                return n
        return None


# --------------------------------------------------------------------------- SQL helpers

STRING_OR_COMMENT_RE = re.compile(r"'(?:[^']|'')*'|--[^\n]*|/\*.*?\*/", re.S)


def mask_sql(sql):
    """Blank out string literals and comments (keeping length and newlines) so regex lints
    don't fire on text inside them."""
    def repl(m):
        s = m.group(0)
        if s.startswith("'"):
            return "'" + re.sub(r"[^\n]", " ", s[1:-1]) + "'"
        return re.sub(r"[^\n]", " ", s)
    return STRING_OR_COMMENT_RE.sub(repl, sql)


TSQL_LINTS = [
    (r"\blimit\s+\d+", "error", "SQL Server has no LIMIT.", "Use SELECT TOP (n) ... or ORDER BY ... OFFSET 0 ROWS FETCH NEXT n ROWS ONLY."),
    (r"\bilike\b", "error", "SQL Server has no ILIKE.", "With SQL Server's usual case-insensitive collation, plain LIKE already ignores case."),
    (r"::\s*\w", "error", "SQL Server doesn't support the :: cast shortcut.", "Write CAST(x AS type) or CONVERT(type, x)."),
    (r"\b(true|false)\b(?!\s*\()", "error", "SQL Server has no true/false literals.", "Use 1 and 0 (a bit column), e.g. WHERE is_enabled = 1."),
    (r"\bnow\s*\(\s*\)", "error", "SQL Server has no NOW().", "Use GETDATE() (or SYSDATETIME())."),
    (r"\bnulls\s+(first|last)\b", "error", "SQL Server doesn't support NULLS FIRST / NULLS LAST.", "Nulls already sort first ascending; use a CASE expression in ORDER BY for anything else."),
    (r"\bas\s+boolean\b|\bboolean\b", "error", "SQL Server has no boolean type.", "Use bit (1/0)."),
    (r"\bdistinct\s+on\b", "error", "SQL Server has no DISTINCT ON.", "Use ROW_NUMBER() OVER (PARTITION BY ... ORDER BY ...) and keep row 1."),
    (r"\bqualify\b", "error", "SQL Server has no QUALIFY.", "Compute the window function in a CTE, then filter in the outer query."),
    (r"\bgroup\s+by\s+(all\b|\d)", "error", "SQL Server can't GROUP BY ALL or by column number.", "Repeat the column expressions in GROUP BY."),
    (r"\bwith\s+recursive\b", "error", "SQL Server writes recursive CTEs with plain WITH.", "Drop the word RECURSIVE."),
    (r"\|\|", "warning", "|| concatenation only works on SQL Server 2025 and Azure SQL.", "For older versions use + or CONCAT()."),
    (r"\bstring_agg\s*\([^)]*\border\s+by\b", "error", "In SQL Server, STRING_AGG's ORDER BY goes outside the brackets.", "STRING_AGG(col, ', ') WITHIN GROUP (ORDER BY col)."),
]


def lint_tsql(sql, is_model=True):
    issues = []
    masked = mask_sql(sql)
    for pattern, level, msg, hint in TSQL_LINTS:
        for m in re.finditer(pattern, masked, re.I):
            issues.append({"level": level, "message": msg, "hint": hint, "line": line_of(sql, m.start())})
            break
    if not is_model:
        return issues
    try:
        tree = sqlglot.parse_one(sql, read="tsql")
    except Exception:
        return issues
    if tree is None:
        return issues
    for sel in tree.find_all(exp.Select):
        if sel.args.get("order") and not (sel.args.get("limit") or sel.args.get("offset") or sel.args.get("fetch")):
            issues.append({
                "level": "error",
                "message": "ORDER BY isn't allowed here in SQL Server without TOP or OFFSET.",
                "hint": "dbt-sqlserver wraps every model in a view, and views can't be ordered. "
                        "Sort when you query the model, not inside it.",
                "line": None})
            break
    top = tree
    while isinstance(top, (exp.Union, exp.Except, exp.Intersect)):
        top = top.left
    if isinstance(top, exp.Select):
        names = []
        for i, e in enumerate(top.expressions, 1):
            if isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star)):
                continue
            if not isinstance(e, (exp.Alias, exp.Column)):
                issues.append({"level": "error",
                               "message": f"Column {i} ({e.sql(dialect='tsql')[:40]}) has no name.",
                               "hint": "SQL Server views need a name for every column: add AS some_name.",
                               "line": None})
                continue
            names.append(e.alias_or_name.lower())
        dupes = sorted(n for n, c in Counter(names).items() if c > 1)
        if dupes:
            issues.append({"level": "error", "message": f"Column name used twice: {', '.join(dupes)}.",
                           "hint": "SQL Server views need unique column names; alias one of them.", "line": None})
    return issues


TEXT_TYPES = {exp.DataType.Type.VARCHAR, exp.DataType.Type.NVARCHAR, exp.DataType.Type.CHAR,
              exp.DataType.Type.NCHAR, exp.DataType.Type.TEXT}


def translate_tsql(sql, schema=None):
    """T-SQL -> DuckDB SQL, fixing what a plain dialect switch gets wrong."""
    from sqlglot.optimizer.annotate_types import annotate_types
    from sqlglot.optimizer.qualify import qualify
    try:
        trees = sqlglot.parse(sql, read="tsql")
    except sqlglot.errors.ParseError as e:
        err = e.errors[0] if e.errors else {}
        raise DojoError("SQL syntax error: " + (err.get("description") or str(e)).split("\n")[0],
                        "sql", line=err.get("line"),
                        hint=f"Near: {err.get('highlight')}" if err.get("highlight") else None)
    trees = [t for t in trees if t is not None]
    if len(trees) != 1:
        raise DojoError(f"A model must be a single SELECT statement (found {len(trees)} statements).", "sql",
                        hint="Remove extra semicolons and statements; dbt wraps your SELECT for you.")
    tree = trees[0]
    if not isinstance(tree, (exp.Query, exp.Subquery)) and not isinstance(tree, exp.Select):
        kind = tree.key.upper()
        raise DojoError(f"A model must be a SELECT, but this is a {kind} statement.", "sql",
                        hint="dbt creates the table or view for you: just write the SELECT.")
    if schema:
        try:
            q = qualify(tree.copy(), schema=schema, dialect="duckdb", validate_qualify_columns=False,
                        quote_identifiers=False, catalog=DATABASE, db="dbo", expand_stars=False)
            annotate_types(q, schema=schema, dialect="duckdb")
            tree = q
        except Exception:
            try:
                annotate_types(tree, dialect="duckdb")
            except Exception:
                pass
    # T-SQL '+' on strings means concatenation
    for node in reversed(list(tree.find_all(exp.Add, bfs=True))):
        if any(getattr(s, "type", None) is not None and s.type.this in TEXT_TYPES for s in (node.left, node.right)):
            new = exp.DPipe(this=node.left.copy(), expression=node.right.copy(), safe=False)
            new.type = exp.DataType.build("VARCHAR")
            if node is tree:
                tree = new
            else:
                node.replace(new)

    def tx(node):
        if isinstance(node, exp.Like):
            return exp.ILike(this=node.this, expression=node.expression)
        if isinstance(node, exp.Convert):
            style = node.args.get("style")
            if style is not None and style.is_int and int(style.name) in (1, 2) and \
                    isinstance(node.expression, (exp.MD5, exp.SHA, exp.SHA2)):
                inner = exp.Upper(this=node.expression)
                return inner if int(style.name) == 2 else exp.DPipe(this=exp.Literal.string("0x"), expression=inner)
        if isinstance(node, exp.DataType) and node.this == exp.DataType.Type.BIT:
            return exp.DataType.build("TINYINT")
        if isinstance(node, exp.Join) and isinstance(node.this, exp.Lateral) and not node.args.get("on"):
            outer = node.this.args.get("cross_apply") is False
            node.this.set("cross_apply", None)
            if outer:
                node.set("side", "LEFT")
                node.set("on", exp.true())
            else:
                node.set("kind", "CROSS")
        if isinstance(node, exp.CurrentTimestamp):
            return exp.cast(exp.CurrentTimestamp(), "TIMESTAMP")
        return node

    tree = tree.transform(tx)
    return tree.sql(dialect="duckdb")


def tsql_type_to_duck(t):
    try:
        dt = exp.DataType.build(str(t), dialect="tsql")
        if dt.this == exp.DataType.Type.BIT:
            return "TINYINT"
        return dt.sql(dialect="duckdb")
    except Exception:
        return str(t)


def py_value(v):
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (datetime.datetime, datetime.date, datetime.time)):
        return v.isoformat(sep=" ") if isinstance(v, datetime.datetime) else v.isoformat()
    if isinstance(v, datetime.timedelta):
        return str(v)
    if isinstance(v, (bytes, bytearray)):
        return "0x" + bytes(v).hex().upper()
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (list, tuple, dict)):
        return json.dumps(v, default=str)
    return v


def norm_value(v):
    v = py_value(v)
    if isinstance(v, float):
        if v == int(v) and abs(v) < 1e15:
            return int(v)
        return round(v, 6)
    if isinstance(v, str):
        return v
    return v


# --------------------------------------------------------------------------- engine


class Engine:
    def __init__(self):
        self.con = duckdb.connect()
        self.con.execute(f"ATTACH ':memory:' AS {DATABASE}; USE {DATABASE};")
        self.con.execute("SET default_collation = 'nocase'; SET integer_division = true;")
        self.bronze = []
        self.tmpdir = tempfile.mkdtemp(prefix="dojo")
        self.logs = []

    # -- data
    def init_bronze(self, tables):
        """tables: [{schema, name, csv, types: {col: tsql type}}]"""
        self.bronze = tables
        self.reset()

    def _load_csv(self, schema, name, text, types=None):
        path = os.path.join(self.tmpdir, f"{schema}__{name}.csv")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        self.con.execute(f"CREATE SCHEMA IF NOT EXISTS {quote(schema)}")
        tclause = ""
        if types:
            items = ", ".join(f"'{k}': '{tsql_type_to_duck(v)}'" for k, v in types.items())
            tclause = f", types = {{{items}}}"
        self.con.execute(
            f"CREATE OR REPLACE TABLE {quote(schema)}.{quote(name)} AS "
            f"SELECT * FROM read_csv('{path}', header = true, auto_detect = true{tclause})")
        os.remove(path)
        return self.con.execute(f"SELECT count(*) FROM {quote(schema)}.{quote(name)}").fetchone()[0]

    def reset(self):
        for (s,) in self.con.execute(
                f"SELECT schema_name FROM information_schema.schemata WHERE catalog_name = '{DATABASE}' "
                "AND schema_name NOT IN ('main', 'information_schema', 'pg_catalog')").fetchall():
            self.con.execute(f"DROP SCHEMA IF EXISTS {quote(s)} CASCADE")
        for t in self.bronze:
            self._load_csv(t.get("schema", "bronze"), t["name"], t["csv"], t.get("types"))

    def catalog_schema(self):
        s = {}
        for db, sch, tbl, col, typ in self.con.execute(
                "SELECT table_catalog, table_schema, table_name, column_name, data_type "
                "FROM information_schema.columns").fetchall():
            s.setdefault(db, {}).setdefault(sch, {}).setdefault(tbl, {})[col] = typ
        return s

    def relation_exists(self, rel):
        r = self.con.execute(
            "SELECT table_type FROM information_schema.tables WHERE table_catalog = ? AND table_schema = ? "
            "AND lower(table_name) = lower(?)", [rel.database or DATABASE, rel.schema, rel.identifier]).fetchone()
        return r[0] if r else None

    def columns_of(self, rel):
        rows = self.con.execute(
            "SELECT column_name, data_type FROM information_schema.columns WHERE table_catalog = ? "
            "AND table_schema = ? AND lower(table_name) = lower(?) ORDER BY ordinal_position",
            [rel.database or DATABASE, rel.schema, rel.identifier]).fetchall()
        return [Column(n, t) for n, t in rows]

    def run_tsql(self, sql, limit=None):
        duck = translate_tsql(sql, self.catalog_schema())
        q = duck if limit is None else f"SELECT * FROM ({duck}) AS dojo_preview LIMIT {int(limit)}"
        try:
            cur = self.con.execute(q)
        except duckdb.Error as e:
            raise self._db_error(e, duck)
        names = [d[0] for d in cur.description] if cur.description else []
        return names, cur.fetchall(), duck

    def _db_error(self, e, duck=None):
        msg = str(e).split("\n")[0]
        hint = None
        m = re.search(r"Table with name (\S+) does not exist", msg)
        if m:
            hint = ("That table or view doesn't exist (yet). Use {{ ref('model_name') }} or "
                    "{{ source('ad', 'table') }} instead of typing table names, so dbt builds things in order.")
        elif "does not exist" in msg and "Function" in msg:
            hint = "This simulator translates T-SQL to run it; that function may not be supported here."
        elif "Referenced column" in msg or "not found in FROM clause" in msg:
            hint = "Check the column name and which table it comes from."
        msg = msg.replace("Catalog Error: ", "").replace("Binder Error: ", "").replace("Parser Error: ", "")
        return DojoError(msg, "sql", hint=hint)

    # -- naming
    def schema_for(self, project, node, macros=None):
        custom = node.config.get("schema")
        if macros and "generate_schema_name" in macros:
            try:
                out = str(macros["generate_schema_name"](custom, node)).strip()
                if out:
                    return out
            except Exception as e:
                raise DojoError(f"generate_schema_name failed: {e}", "compile", node.path)
        return TARGET["schema"] if not custom else f"{TARGET['schema']}_{str(custom).strip()}"

    def relation_for(self, project, node, macros=None):
        if node.kind == "source":
            return Relation(node.config.get("database", DATABASE), node.config["schema"], node.config["identifier"])
        schema = self.schema_for(project, node, macros)
        ident = node.config.get("alias") or node.name
        kind = "view" if node.config.get("materialized") == "view" else "table"
        return Relation(DATABASE, schema, ident, kind)

    # -- jinja
    def make_env(self, project, node, execute, record, ephemerals=None):
        env = jinja2.Environment(extensions=["jinja2.ext.do", "jinja2.ext.loopcontrols"],
                                 undefined=jinja2.Undefined, keep_trailing_newline=True)
        macros = {}

        def wrap(m):
            def call(*a, **k):
                try:
                    out = m(*a, **k)
                except MacroReturn as r:
                    return r.value
                return out
            call.__name__ = getattr(m, "name", "macro")
            call._macro = m
            return call

        class Namespace:
            def __init__(self, prefix):
                self._prefix = prefix

            def __getattr__(self, name):
                key = f"{self._prefix}__{name}"
                if key in macros:
                    return macros[key]
                raise DojoError(f"'{self._prefix}.{name}' is not available in this simulator.", "compile", node.path if node else None,
                                hint="Supported: dbt_utils.generate_surrogate_key, star, get_column_values, and a few dbt.* cross-database macros.")

        def ref(*args, **kw):
            name = args[-1] if args else kw.get("name")
            if "version" in kw or "v" in kw:
                pass
            if name not in record["refs"]:
                record["refs"].append(name)
            target = project.model(name)
            if target is None:
                raise DojoError(f"'{node.name if node else 'this'}' depends on a node named '{name}' which was not found.",
                                "dag", node.path if node else None,
                                hint="Check the spelling: ref() takes the model's file name without .sql.")
            if target.config.get("materialized") == "ephemeral":
                if ephemerals is not None:
                    ephemerals.add(target.name)
                return f"__dbt__cte__{target.name}"
            return self.relation_for(project, target, macros)

        def source(source_name, table_name):
            key = (source_name, table_name)
            if key not in record["sources"]:
                record["sources"].append(key)
            src = project.sources.get(key)
            if src is None:
                known = ", ".join(f"{a}.{b}" for a, b in project.sources) or "none"
                raise DojoError(f"Source '{source_name}.{table_name}' was not found.", "dag", node.path if node else None,
                                hint=f"Sources are declared in a .yml file under sources:. Known sources: {known}.")
            return self.relation_for(project, src)

        def config(*args, **kw):
            if args and isinstance(args[0], dict):
                kw = {**args[0], **kw}
            record["config"].update(kw)
            if node is not None:
                node.config.update(kw)
            return ""

        def var(name, default=jinja2.Undefined):
            if name in project.vars:
                return project.vars[name]
            if default is jinja2.Undefined:
                raise DojoError(f"Required var '{name}' not found in config.", "compile", node.path if node else None,
                                hint="Add it under vars: in dbt_project.yml, or give var() a default: var('name', 90).")
            return default

        def env_var(name, default=jinja2.Undefined):
            if name in ENV_VARS:
                return ENV_VARS[name]
            if default is jinja2.Undefined:
                raise DojoError(f"Env var required but not provided: '{name}'.", "compile", node.path if node else None)
            return default

        def is_incremental():
            if node is None or not execute:
                return False
            if node.config.get("materialized") != "incremental" or project.full_refresh:
                return False
            return self.relation_exists(self.relation_for(project, node, macros)) is not None

        def do_return(value):
            raise MacroReturn(value)

        def log(msg, info=False):
            self.logs.append(str(msg))
            return ""

        def raise_compiler_error(msg, *a):
            raise DojoError(str(msg), "compile", node.path if node else None)

        def warn(msg, *a):
            self.logs.append("WARNING: " + str(msg))
            return ""

        def run_query(sql):
            if not execute:
                return None
            names, rows, _ = self.run_tsql(str(sql))
            return AgateTable(names, rows)

        def dispatch(macro_name, macro_namespace=None):
            for cand in (f"{TARGET['type']}__{macro_name}", f"default__{macro_name}"):
                if macro_namespace and f"{macro_namespace}__{cand}" in macros:
                    return macros[f"{macro_namespace}__{cand}"]
                if cand in macros:
                    return macros[cand]
            raise DojoError(f"adapter.dispatch found no macro for '{macro_name}'. "
                            f"It looked for sqlserver__{macro_name} and default__{macro_name}.", "compile",
                            node.path if node else None)

        class Adapter:
            def dispatch(self_, macro_name, macro_namespace=None):
                return dispatch(macro_name, macro_namespace)

            def get_columns_in_relation(self_, relation):
                if not execute or not isinstance(relation, Relation):
                    return []
                return self.columns_of(relation)

            def get_relation(self_, database=None, schema=None, identifier=None):
                rel = Relation(database or DATABASE, schema, identifier)
                kind = self.relation_exists(rel) if execute else None
                return rel if kind else None

            def quote(self_, s):
                return quote(s)

            def type(self_):
                return TARGET["type"]

        this = self.relation_for(project, node, macros) if node is not None and node.kind in ("model", "seed") else None

        class Exceptions:
            pass

        exc = Exceptions()
        exc.raise_compiler_error = raise_compiler_error
        exc.warn = warn

        class Modules:
            pass

        mods = Modules()
        mods.datetime = datetime
        mods.re = re

        class Flags:
            FULL_REFRESH = project.full_refresh
            WHICH = "build"

        env.globals.update({
            "ref": ref, "source": source, "config": config, "var": var, "env_var": env_var,
            "is_incremental": is_incremental, "return": do_return, "log": log, "print": log,
            "run_query": run_query, "execute": execute, "adapter": Adapter(), "this": this,
            "target": dict(TARGET), "exceptions": exc, "modules": mods, "flags": Flags(),
            "run_started_at": datetime.datetime(2026, 12, 15, 2, 0, 0),
            "invocation_id": "00000000-0000-0000-0000-000000000000",
            "model": {"name": node.name if node else None, "config": node.config if node else {},
                      "unique_id": node.unique_id if node else None},
            "fromjson": json.loads, "tojson": json.dumps, "zip": zip, "set": set,
            "local_md5": lambda s: hashlib.md5(str(s).encode()).hexdigest(),
            "doc": lambda name: f"(doc: {name})",
            "dbt_utils": Namespace("dbt_utils"), "dbt": Namespace("dbt"),
        })

        sources_to_load = [("(built-in)", BUILTIN_MACROS)] + sorted(project.macro_files.items())
        for path, src in sources_to_load:
            try:
                tmpl = env.from_string(preprocess_macro_source(src))
                module = tmpl.make_module({})
            except jinja2.TemplateSyntaxError as e:
                raise DojoError(f"Jinja syntax error in {path}: {e.message}", "compile", path, e.lineno,
                                hint=jinja_hint(e.message))
            except DojoError:
                raise
            except Exception as e:
                raise DojoError(f"Error loading macros from {path}: {e}", "compile", path)
            for attr in dir(module):
                if attr.startswith("_"):
                    continue
                val = getattr(module, attr)
                if isinstance(val, jinja2.runtime.Macro):
                    macros[attr] = wrap(val)
        env.globals.update({k: v for k, v in macros.items() if not k.startswith(("dbt_utils__", "dbt__"))})
        env.dojo_macros = macros
        return env

    def render(self, project, node, execute=True, text=None, extra=None):
        record = {"refs": [], "sources": [], "config": {}}
        ephemerals = set()
        env = self.make_env(project, node, execute, record, ephemerals)
        src = node.raw if text is None else text
        try:
            tmpl = env.from_string(src)
            out = tmpl.render(**(extra or {}))
        except MacroReturn as r:
            out = str(r.value)
        except jinja2.TemplateSyntaxError as e:
            raise DojoError(f"Jinja syntax error: {e.message}", "compile", node.path, e.lineno, hint=jinja_hint(e.message))
        except DojoError:
            raise
        except jinja2.UndefinedError as e:
            raise DojoError(f"Jinja error: {e.message}", "compile", node.path, jinja_lineno(),
                            hint="Something you called isn't defined. Check the spelling of macros and functions.")
        except TypeError as e:
            raise DojoError(f"Jinja error: {e}", "compile", node.path, jinja_lineno(),
                            hint="Check the arguments you passed (number, order, and quotes around strings).")
        except Exception as e:
            raise DojoError(f"Jinja error: {type(e).__name__}: {e}", "compile", node.path, jinja_lineno())
        return out, record, ephemerals, env

    def compile_node(self, project, node, execute=True):
        """Return dict with compiled T-SQL plus info. Parses first so config()/refs are known."""
        sql, record, ephemerals, env = self.render(project, node, execute=execute)
        node.refs = record["refs"]
        node.sources = record["sources"]
        if ephemerals:
            ctes = []
            self._collect_ephemerals(project, ephemerals, ctes, set(), execute)
            sql = inject_ctes(sql, ctes)
        return {"sql": sql, "refs": record["refs"], "sources": record["sources"], "config": dict(node.config),
                "macros": env.dojo_macros}

    def _collect_ephemerals(self, project, names, out, seen, execute):
        for name in sorted(names):
            if name in seen:
                continue
            seen.add(name)
            n = project.model(name)
            sql, record, inner, _ = self.render(project, n, execute=execute)
            if inner:
                self._collect_ephemerals(project, inner, out, seen, execute)
            out.append((f"__dbt__cte__{name}", sql.strip()))

    # -- DAG
    def parse(self, project):
        """Render every model/test once without touching data to discover refs and config()."""
        errors = []
        for n in project.nodes.values():
            if n.kind not in ("model", "test"):
                continue
            try:
                _, record, _, _ = self.render(project, n, execute=False)
                n.refs = list(record["refs"])
                n.sources = list(record["sources"])
            except DojoError as e:
                n.parse_error = e
                errors.append(e)
        self._make_generic_tests(project)
        for n in project.nodes.values():
            deps = []
            for r in n.refs:
                t = project.model(r)
                if t is not None:
                    deps.append(t.unique_id)
            for s in n.sources:
                if s in project.sources:
                    deps.append(project.sources[s].unique_id)
            n.depends_on = list(dict.fromkeys(deps))
        return errors

    def _make_generic_tests(self, project):
        def add_tests(parent_kind, parent_name, model_expr, tests, column=None, base_path=None, parent_id=None):
            for t in as_list(tests):
                if isinstance(t, str):
                    tname, args = t, {}
                elif isinstance(t, dict) and len(t) >= 1:
                    tname = next(iter(t))
                    args = t[tname] or {}
                    if not isinstance(args, dict):
                        args = {}
                else:
                    continue
                args = dict(args)
                cfg = dict(args.pop("config", {}) or {})
                for k in ("severity", "where", "tags"):
                    if k in args:
                        cfg[k] = args.pop(k)
                kwargs = dict(args.pop("arguments", {}) or {})
                kwargs.update({k: v for k, v in args.items() if k != "name"})
                short = tname.split(".")[-1]
                bits = [short, parent_name.replace(".", "_")] + ([column] if column else [])
                if short == "accepted_values" and "values" in kwargs:
                    bits.append("_".join(str(v) for v in as_list(kwargs["values"])))
                if short == "relationships" and "to" in kwargs:
                    to = re.sub(r"\W+", "_", str(kwargs["to"])).strip("_")
                    bits.append(f"{to}_{kwargs.get('field', '')}")
                name = re.sub(r"\W+", "_", "_".join(bits)).strip("_")
                if len(name) > 63:
                    name = name[:50] + "_" + hashlib.md5(name.encode()).hexdigest()[:8]
                base = name
                i = 2
                while f"test.{name}" in project.nodes:
                    name = f"{base}_{i}"
                    i += 1
                n = Node("test", name, base_path or "")
                n.config = cfg
                n.test_meta = {"generic": True, "test_name": tname, "column": column, "kwargs": kwargs,
                               "parent_kind": parent_kind, "parent_name": parent_name, "model_expr": model_expr,
                               "parent_id": parent_id}
                if parent_kind == "source":
                    n.sources = [tuple(parent_name.split(".", 1))]
                else:
                    n.refs = [parent_name]
                if short == "relationships" and "to" in kwargs:
                    m = re.match(r"""\s*ref\(\s*['"]([^'"]+)['"]\s*\)""", str(kwargs["to"]))
                    if m:
                        n.refs.append(m.group(1))
                    m = re.match(r"""\s*source\(\s*['"]([^'"]+)['"]\s*,\s*['"]([^'"]+)['"]\s*\)""", str(kwargs["to"]))
                    if m:
                        n.sources.append((m.group(1), m.group(2)))
                project.nodes[n.unique_id] = n

        for n in list(project.nodes.values()):
            if n.kind not in ("model", "seed"):
                continue
            props = (project.yml_models if n.kind == "model" else project.yml_seeds).get(n.name) or {}
            path = project.yml_path_of.get((n.kind, n.name))
            expr = f"ref('{n.name}')"
            add_tests(n.kind, n.name, expr, props.get("data_tests") or props.get("tests"), None, path, n.unique_id)
            for col in props.get("columns") or []:
                if isinstance(col, dict) and col.get("name"):
                    add_tests(n.kind, n.name, expr, col.get("data_tests") or col.get("tests"), col["name"], path, n.unique_id)
        for (sname, tname), src in project.sources.items():
            expr = f"source('{sname}', '{tname}')"
            add_tests("source", f"{sname}.{tname}", expr, getattr(src, "yml_tests", []), None, src.path, src.unique_id)
            for col in src.columns.values():
                add_tests("source", f"{sname}.{tname}", expr, col.get("data_tests") or col.get("tests"),
                          col.get("name"), src.path, src.unique_id)
        for (missing_kind, name), path in project.yml_path_of.items():
            if project.nodes.get(f"{missing_kind}.{name}") is None:
                project.warnings.append(f"{path} describes {missing_kind} '{name}', but there is no file for it.")

    def toposort(self, project, ids, tests_first=False):
        order, state = [], {}
        nodes = project.nodes
        extra = {}
        if tests_first:
            # dbt build: a model's children wait for the model's tests
            tests_of = {}
            for u in ids:
                n = nodes[u]
                if n.kind == "test" and len(n.depends_on) == 1:
                    tests_of.setdefault(n.depends_on[0], []).append(u)
            for u in ids:
                n = nodes[u]
                if n.kind != "test":
                    extra[u] = [t for d in n.depends_on for t in tests_of.get(d, [])]

        def visit(uid, stack):
            if state.get(uid) == 2:
                return
            if state.get(uid) == 1:
                cyc = " -> ".join(nodes[s].name for s in stack + [uid] if s in nodes)
                raise DojoError(f"Found a cycle: {cyc}.", "dag", nodes[uid].path,
                                hint="A model can't ref() itself or anything downstream of it.")
            state[uid] = 1
            for d in (nodes[uid].depends_on if uid in nodes else []) + extra.get(uid, []):
                if d in nodes and d in ids:
                    visit(d, stack + [uid])
            state[uid] = 2
            order.append(uid)

        for uid in sorted(ids, key=lambda u: (nodes[u].kind != "seed", nodes[u].name)):
            visit(uid, [])
        return order

    def select(self, project, selector, kinds=("seed", "model", "test")):
        nodes = project.nodes
        children = {}
        for n in nodes.values():
            for d in n.depends_on:
                children.setdefault(d, set()).add(n.unique_id)

        def ancestors(uid, acc):
            for d in nodes[uid].depends_on if uid in nodes else []:
                if d in nodes and d not in acc:
                    acc.add(d)
                    ancestors(d, acc)
            return acc

        def descendants(uid, acc):
            for c in children.get(uid, ()):
                if c not in acc:
                    acc.add(c)
                    descendants(c, acc)
            return acc

        if not selector or not str(selector).strip():
            chosen = {u for u, n in nodes.items() if n.kind in ("seed", "model")}
        else:
            chosen = set()
            for tok in str(selector).split():
                up = tok.startswith("+")
                down = tok.endswith("+")
                core = tok.strip("+")
                if core.startswith("path:"):
                    p = core[5:].rstrip("/")
                    base = {u for u, n in nodes.items() if n.path == p or n.path.startswith(p + "/")}
                elif core.startswith("tag:"):
                    t = core[4:]
                    base = {u for u, n in nodes.items() if t in as_list(n.config.get("tags"))}
                elif core.startswith("config.materialized:"):
                    m = core.split(":", 1)[1]
                    base = {u for u, n in nodes.items() if n.config.get("materialized") == m}
                else:
                    base = {u for u, n in nodes.items() if n.name == core and n.kind in ("model", "seed", "test")}
                    if not base:
                        raise DojoError(f"Nothing matches the selector '{tok}'.", "dag",
                                        hint="Use a model name, +name for it and everything upstream, name+ for downstream, path:models/staging or tag:x.")
                for u in list(base):
                    chosen.add(u)
                    if up:
                        chosen |= ancestors(u, set())
                    if down:
                        chosen |= descendants(u, set())
        # tests whose parents are all selected come along
        for u, n in nodes.items():
            if n.kind == "test" and n.depends_on and all(d in chosen or nodes.get(d, Node("source", "", "")).kind == "source"
                                                          for d in n.depends_on):
                if any(d in chosen for d in n.depends_on):
                    chosen.add(u)
        return {u for u in chosen if nodes[u].kind in kinds}

    # -- materialize
    def ddl_preview(self, node, rel, sql):
        m = node.config.get("materialized")
        body = sql.strip().rstrip(";")
        tmp = f'"{rel.schema}"."{rel.identifier}__dbt_tmp_vw"'
        target = f'"{rel.schema}"."{rel.identifier}"'
        if m == "view":
            return f"-- what dbt-sqlserver sends (simplified)\nCREATE VIEW {target} AS\n{body};"
        if m == "table":
            return ("-- what dbt-sqlserver sends (simplified): it builds a temporary view,\n"
                    "-- copies it into a new table, then swaps names\n"
                    f"CREATE VIEW {tmp} AS\n{body};\n\nSELECT * INTO {target}__dbt_tmp FROM {tmp};\n"
                    f"DROP VIEW {tmp};\n-- then: rename old table away, rename the new one in place")
        if m == "incremental":
            key = node.config.get("unique_key")
            if key:
                keys = as_list(key)
                cond = " AND ".join(f"t.{k} = s.{k}" for k in keys)
                return ("-- first run (or --full-refresh): same as a table\n"
                        "-- later runs: put the new rows in a temp table, then\n"
                        f"DELETE t FROM {target} t WHERE EXISTS (\n    SELECT 1 FROM #new_rows s WHERE {cond});\n"
                        f"INSERT INTO {target} SELECT * FROM #new_rows;")
            return ("-- first run (or --full-refresh): same as a table\n"
                    f"-- later runs (no unique_key): append the new rows\nINSERT INTO {target}\n{body};")
        if m == "ephemeral":
            return "-- ephemeral: nothing is created. The SQL is pasted into\n-- downstream models as a CTE named __dbt__cte__" + node.name
        return ""

    def materialize(self, project, node, compiled):
        rel = self.relation_for(project, node, compiled["macros"])
        m = node.config.get("materialized", "view")
        if m == "ephemeral":
            return rel, None
        if m not in ("view", "table", "incremental"):
            raise DojoError(f"Unknown materialization '{m}'.", "config", node.path,
                            hint="Use view, table, incremental or ephemeral.")
        duck = translate_tsql(compiled["sql"], self.catalog_schema())
        s, t = quote(rel.schema), quote(rel.identifier)
        self.con.execute(f"CREATE SCHEMA IF NOT EXISTS {s}")
        existing = self.relation_exists(rel)
        try:
            if m == "incremental" and existing and not project.full_refresh:
                self.con.execute(f"CREATE OR REPLACE TEMP TABLE dojo_new_rows AS {duck}")
                key = node.config.get("unique_key")
                if key:
                    keys = as_list(key)
                    cond = " AND ".join(f"t.{quote(k)} = s.{quote(k)}" for k in keys)
                    self.con.execute(f"DELETE FROM {s}.{t} AS t WHERE EXISTS (SELECT 1 FROM dojo_new_rows s WHERE {cond})")
                self.con.execute(f"INSERT INTO {s}.{t} BY NAME SELECT * FROM dojo_new_rows")
                n = self.con.execute("SELECT count(*) FROM dojo_new_rows").fetchone()[0]
                self.con.execute("DROP TABLE dojo_new_rows")
                return rel, n
            if existing:
                if existing == "VIEW":
                    self.con.execute(f"DROP VIEW {s}.{t}")
                else:
                    self.con.execute(f"DROP TABLE {s}.{t}")
            if m == "view":
                self.con.execute(f"CREATE VIEW {s}.{t} AS {duck}")
                return rel, None
            self.con.execute(f"CREATE TABLE {s}.{t} AS {duck}")
            return rel, self.con.execute(f"SELECT count(*) FROM {s}.{t}").fetchone()[0]
        except duckdb.Error as e:
            raise self._db_error(e, duck)

    def load_seed(self, project, node):
        rel = self.relation_for(project, node)
        types = node.config.get("column_types") or {}
        n = self._load_csv(rel.schema, rel.identifier, node.raw, types)
        return rel, n

    def test_sql(self, project, node):
        meta = node.test_meta
        if meta.get("singular"):
            c = self.compile_node(project, node)
            return c["sql"]
        tname = meta["test_name"]
        short = tname.split(".")[-1]
        pkg = tname.split(".")[0] if "." in tname else None
        macro_name = f"{pkg}__test_{short}" if pkg else f"test_{short}"
        kwargs = dict(meta["kwargs"])
        where = node.config.get("where")
        model_expr = meta["model_expr"]
        lines = ["{% set __model = " + model_expr + " %}"]
        if where:
            lines.append("{% set __model = '(select * from ' ~ __model ~ ' where " + str(where).replace("'", "\\'") + ") dbt_subquery' %}")
        call_args = ["model=__model"]
        if meta.get("column"):
            call_args.append("column_name='" + str(meta["column"]) + "'")
        extra = {}
        for k, v in kwargs.items():
            if k == "to" and isinstance(v, str) and ("ref(" in v or "source(" in v):
                lines.append("{% set __to = " + v + " %}")
                call_args.append("to=__to")
            else:
                extra["__arg_" + k] = v
                call_args.append(f"{k}=__arg_{k}")
        lines.append("{{ " + macro_name + "(" + ", ".join(call_args) + ") }}")
        text = "\n".join(lines)
        probe = self.make_env(project, node, False, {"refs": [], "sources": [], "config": {}})
        if macro_name not in probe.dojo_macros:
            raise DojoError(f"No generic test named '{tname}'.", "compile", node.path,
                            hint="Built in: unique, not_null, accepted_values, relationships. "
                                 "Custom ones are {% test name(model, column_name) %} blocks in macros/.")
        sql, _, ephemerals, _ = self.render(project, node, execute=True, text=text, extra=extra)
        return sql.strip()

    def run_test(self, project, node):
        sql = self.test_sql(project, node)
        duck = translate_tsql(sql, self.catalog_schema())
        try:
            failures = self.con.execute(f"SELECT count(*) FROM ({duck}) AS dbt_internal_test").fetchone()[0]
            sample_cur = self.con.execute(f"SELECT * FROM ({duck}) AS dbt_internal_test LIMIT 5")
            names = [d[0] for d in sample_cur.description]
            sample = [[py_value(v) for v in r] for r in sample_cur.fetchall()]
        except duckdb.Error as e:
            raise self._db_error(e, duck)
        return failures, sql, {"columns": names, "rows": sample}

    # -- commands
    def build(self, project, selector=None, command="build", kinds=None):
        """Run a dbt command. Returns {ok, log, results, nodes}."""
        t0 = time.time()
        self.logs = []
        log = []
        results = []
        parse_errors = self.parse(project)
        kinds = {"build": ("seed", "model", "test"), "run": ("model",), "test": ("test",),
                 "seed": ("seed",), "compile": ("model", "test")}[command] if kinds is None else kinds
        chosen = self.select(project, selector, kinds)
        if command == "test" and selector:
            # dbt test -s model selects the model's tests
            sel = self.select(project, selector, ("seed", "model", "test"))
            chosen = {u for u in sel if project.nodes[u].kind == "test"}
        order = self.toposort(project, chosen, tests_first=(command == "build"))
        counts = Counter(project.nodes[u].kind for u in project.nodes)
        log.append("Running with dbt-dojo (a dbt look-alike in your browser)")
        log.append(f"Found {counts['model']} models, {counts['seed']} seeds, {counts['test']} data tests, "
                   f"{len(project.sources)} sources")
        for w in project.warnings:
            log.append("[WARNING] " + w)
        log.append("")
        total = len(order)
        failed = set()
        test_failed_parents = set()
        status_count = Counter()

        for i, uid in enumerate(order, 1):
            n = project.nodes[uid]
            res = {"id": uid, "name": n.name, "kind": n.kind, "path": n.path,
                   "materialized": n.config.get("materialized"), "status": None}
            started = time.time()
            # models skip when anything upstream failed, including a failed test on a parent;
            # tests only skip when their model itself didn't build
            blockers = failed if n.kind != "test" else (failed - test_failed_parents)
            upstream_failed = [d for d in n.depends_on if d in blockers]
            label = {"seed": "seed file", "test": "test"}.get(n.kind, f"sql {n.config.get('materialized', 'view')} model")
            if upstream_failed:
                res["status"] = "skipped"
                res["message"] = "Skipped because " + project.nodes[upstream_failed[0]].name + " failed upstream."
                log.append(f"{i} of {total} SKIP {label} {n.name}")
                failed.add(uid)
                status_count["SKIP"] += 1
                results.append(res)
                continue
            try:
                if getattr(n, "parse_error", None):
                    raise n.parse_error
                if n.kind == "seed":
                    if command == "compile":
                        continue
                    rel, rows = self.load_seed(project, n)
                    res.update(status="success", rows=rows, relation=rel.short())
                    log.append(f"{i} of {total} OK loaded seed file {rel.short()} [INSERT {rows} in {time.time() - started:.2f}s]")
                    status_count["PASS"] += 1
                elif n.kind == "model":
                    c = self.compile_node(project, n)
                    res["compiled"] = c["sql"]
                    res["materialized"] = n.config.get("materialized")
                    label = f"sql {n.config.get('materialized', 'view')} model"
                    issues = lint_tsql(c["sql"], True)
                    res["lint"] = issues
                    errs = [x for x in issues if x["level"] == "error"]
                    if errs:
                        e = errs[0]
                        raise DojoError("SQL Server would reject this: " + e["message"], "tsql", n.path, e.get("line"), e["hint"])
                    if command == "compile":
                        res["status"] = "success"
                        log.append(f"{i} of {total} compiled {n.name}")
                        results.append(res)
                        continue
                    was_incremental = n.config.get("materialized") == "incremental" and \
                        self.relation_exists(self.relation_for(project, n, c["macros"])) is not None and not project.full_refresh
                    rel, rows = self.materialize(project, n, c)
                    res["relation"] = rel.short()
                    res["incremental_run"] = was_incremental
                    res["ddl"] = self.ddl_preview(n, rel, c["sql"])
                    if n.config.get("materialized") == "ephemeral":
                        log.append(f"{i} of {total} OK ephemeral model {n.name} (nothing to create)")
                    elif was_incremental:
                        log.append(f"{i} of {total} OK incremental model {rel.short()} [INSERT {rows} in {time.time() - started:.2f}s]")
                    else:
                        what = "SELECT " + str(rows) if rows is not None else "OK"
                        log.append(f"{i} of {total} OK created {label} {rel.short()} [{what} in {time.time() - started:.2f}s]")
                    res["status"] = "success"
                    res["rows"] = rows
                    status_count["PASS"] += 1
                elif n.kind == "test":
                    if command == "compile":
                        res["compiled"] = self.test_sql(project, n)
                        res["status"] = "success"
                        results.append(res)
                        continue
                    failures, sql, sample = self.run_test(project, n)
                    res["compiled"] = sql
                    res["failures"] = failures
                    res["sample"] = sample
                    severity = str(n.config.get("severity", "error")).lower()
                    if failures == 0:
                        res["status"] = "pass"
                        status_count["PASS"] += 1
                        log.append(f"{i} of {total} PASS {n.name} [PASS in {time.time() - started:.2f}s]")
                    elif severity == "warn":
                        res["status"] = "warn"
                        status_count["WARN"] += 1
                        log.append(f"{i} of {total} WARN {failures} {n.name} [WARN {failures}]")
                    else:
                        res["status"] = "fail"
                        status_count["ERROR"] += 1
                        failed.add(uid)
                        log.append(f"{i} of {total} FAIL {failures} {n.name} [FAIL {failures}]")
                        # downstream of the tested model is skipped in dbt build
                        if command == "build":
                            parent = (n.test_meta or {}).get("parent_id")
                            if not parent and len(n.depends_on) == 1:
                                parent = n.depends_on[0]
                            if parent and parent not in failed:
                                failed.add(parent)
                                test_failed_parents.add(parent)
            except DojoError as e:
                if e.path is None:
                    e.path = n.path
                res["status"] = "error"
                res["error"] = e.to_dict()
                failed.add(uid)
                status_count["ERROR"] += 1
                log.append(f"{i} of {total} ERROR {label} {n.name}")
                log.append(f"    {e.message}")
                if e.hint:
                    log.append(f"    Hint: {e.hint}")
            results.append(res)

        log.extend(self.logs)
        log.append("")
        log.append(f"Finished running {total} nodes in {time.time() - t0:.2f}s.")
        ok = status_count["ERROR"] == 0
        log.append("Completed successfully" if ok else f"Completed with {status_count['ERROR']} error(s)")
        log.append(f"Done. PASS={status_count['PASS']} WARN={status_count['WARN']} ERROR={status_count['ERROR']} "
                   f"SKIP={status_count['SKIP']} TOTAL={total}")
        if not total:
            log.insert(-3, "Nothing to do: the selection matched no nodes.")
        return {"ok": ok, "log": log, "results": results,
                "parse_errors": [e.to_dict() for e in parse_errors]}


def jinja_lineno():
    """Best effort: the template line from the current traceback."""
    import sys
    tb = sys.exc_info()[2]
    line = None
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == "<template>":
            line = tb.tb_lineno
        tb = tb.tb_next
    return line


def jinja_hint(message):
    m = message.lower()
    if "unexpected '}'" in m or "expected token 'end of print statement'" in m:
        return "Check your braces: expressions use {{ ... }} and statements use {% ... %}."
    if "unknown tag" in m and "endif" in m or "endfor" in m:
        return "An {% end... %} tag doesn't match its opening {% if %} / {% for %}."
    if "unexpected end of template" in m:
        return "Something was opened but never closed: {% if %} needs {% endif %}, {% for %} needs {% endfor %}, {% macro %} needs {% endmacro %}."
    if "unknown tag" in m:
        return "That isn't a Jinja tag. Common ones: if, for, set, macro, call, do."
    return None


LEADING_RE = re.compile(r"\A(\s*(--[^\n]*\n|/\*.*?\*/))*\s*", re.S)


def inject_ctes(sql, ctes):
    """dbt pastes ephemeral models into the query as CTEs. If the query already starts with
    WITH, they join that list; otherwise a new WITH is added."""
    if not ctes:
        return sql
    block = ",\n".join(f"{name} as (\n{body}\n)" for name, body in ctes)
    lead = LEADING_RE.match(sql)
    start = lead.end() if lead else 0
    rest = sql[start:]
    if re.match(r"with\b", rest, re.I):
        return sql[:start] + "with " + block + ",\n" + rest[4:].lstrip()
    return sql[:start] + "with " + block + "\n" + rest


# --------------------------------------------------------------------------- checking exercises


def table_result(engine, rel):
    cur = engine.con.execute(f"SELECT * FROM {quote(rel.schema)}.{quote(rel.identifier)}")
    names = [d[0] for d in cur.description]
    return names, cur.fetchall()


def compare_results(exp_names, exp_rows, act_names, act_rows, ordered=False):
    items = []
    en = [n.lower() for n in exp_names]
    an = [n.lower() for n in act_names]
    if set(en) != set(an):
        missing = [n for n, l in zip(exp_names, en) if l not in an]
        extra = [n for n, l in zip(act_names, an) if l not in en]
        msg = "Your columns don't match."
        if missing:
            msg += " Missing: " + ", ".join(missing) + "."
        if extra:
            msg += " Not expected: " + ", ".join(extra) + "."
        items.append({"ok": False, "text": msg})
        return items
    items.append({"ok": True, "text": f"Columns match ({len(exp_names)})."})
    idx = [an.index(l) for l in en]
    a = [tuple(norm_value(r[i]) for i in idx) for r in act_rows]
    e = [tuple(norm_value(v) for v in r) for r in exp_rows]
    if len(a) != len(e):
        items.append({"ok": False, "text": f"Expected {len(e)} rows, you have {len(a)}."})
    if ordered:
        same = a == e
    else:
        same = Counter(a) == Counter(e)
    if same:
        items.append({"ok": True, "text": f"All {len(e)} rows match."})
    else:
        ca, ce = Counter(a), Counter(e)
        missing = list((ce - ca).elements())[:3]
        extra = list((ca - ce).elements())[:3]
        if len(a) == len(e) and not missing and ordered:
            items.append({"ok": False, "text": "Right rows, wrong order."})
        else:
            text = "Some rows differ from the expected result."
            items.append({"ok": False, "text": text,
                          "diff": {"columns": exp_names,
                                   "expected_not_found": [list(r) for r in missing],
                                   "unexpected": [list(r) for r in extra]}})
    return items


def norm_code(s):
    return re.sub(r"\s+", "", str(s)).replace('"', "'").lower()


def run_scenario(engine, files, spec):
    engine.reset()
    project = Project(files, spec.get("vars"))
    runs = []
    cmp = spec.get("compare") or {}
    steps = spec.get("steps") or [{"build": spec.get("select") or ("+" + cmp["model"] if cmp.get("model") else None)}]
    for st in steps:
        if "sql" in st:
            engine.con.execute(st["sql"])
            continue
        p = Project(files, spec.get("vars"), full_refresh=bool(st.get("full_refresh")))
        out = engine.build(p, st.get("build"), st.get("command", "build"))
        runs.append(out)
        project = p
    return project, runs


def check_exercise(engine, spec):
    """spec: files, solution_files, compare {model, ordered}, checks [...], steps [...]"""
    items = []
    user_files = spec["files"]
    try:
        project, runs = run_scenario(engine, user_files, spec)
    except DojoError as e:
        return {"passed": False, "items": [{"ok": False, "text": e.message, "hint": e.hint}], "error": e.to_dict()}
    last = runs[-1] if runs else {"results": [], "log": []}
    log = [l for r in runs for l in r["log"]]
    errors = [r for run in runs for r in run["results"] if r["status"] == "error"]
    target = spec.get("edit")
    if errors:
        e = errors[0]["error"]
        return {"passed": False, "log": log,
                "items": [{"ok": False, "text": f"{errors[0]['name']}: {e['message']}", "hint": e.get("hint")}],
                "error": e}
    user_res = {r["name"]: r for run in runs for r in run["results"]}
    user_by_run = [{r["name"]: r for r in run["results"]} for run in runs]
    actual = None
    cmp = spec.get("compare")
    if cmp and cmp.get("test"):
        tname = cmp["test"]
        ur = user_res.get(tname)
        if not ur or ur["kind"] != "test":
            return {"passed": False, "log": log, "items": [{"ok": False, "text": f"Test '{tname}' wasn't found. Is the file in tests/ with that name?"}]}
        try:
            _, sruns = run_scenario(engine, spec["solution_files"], spec)
            sr = {r["name"]: r for run in sruns for r in run["results"]}.get(tname)
        except DojoError as e:
            return {"passed": False, "log": log, "items": [{"ok": False, "text": "Internal problem: " + e.message}]}
        want, got = sr.get("failures"), ur.get("failures")
        items.append({"ok": want == got,
                      "text": f"Your test finds {got} bad row(s)" + ("." if want == got else f"; expected {want}.")})
        preview = {"columns": ur["sample"]["columns"], "rows": ur["sample"]["rows"], "total": got} if ur.get("sample") else None
        raw = user_files.get(target, "") if target else ""
        for chk in spec.get("checks") or []:
            items.append(run_check(chk, raw, {"project": project, "results": user_res, "runs": user_by_run}))
        return {"passed": all(i["ok"] for i in items), "items": items, "log": log, "preview": preview}
    if cmp:
        node = project.model(cmp["model"])
        if node is None:
            return {"passed": False, "log": log, "items": [{"ok": False, "text": f"Model '{cmp['model']}' wasn't found. Did you rename the file?"}]}
        rel = engine.relation_for(project, node)
        if node.config.get("materialized") == "ephemeral":
            c = engine.compile_node(project, node)
            act_names, act_rows, _ = engine.run_tsql(c["sql"])
        else:
            try:
                act_names, act_rows = table_result(engine, rel)
            except duckdb.Error:
                return {"passed": False, "log": log, "items": [{"ok": False, "text": f"{cmp['model']} wasn't built."}]}
        actual = (act_names, act_rows)
    checks_ctx = {"project": project, "results": user_res, "runs": user_by_run}
    # solution
    if cmp:
        try:
            sproject, sruns = run_scenario(engine, spec["solution_files"], spec)
            snode = sproject.model(cmp["model"])
            serr = [r for run in sruns for r in run["results"] if r["status"] == "error"]
            if serr:
                raise DojoError("The reference solution failed: " + serr[0]["error"]["message"])
            if snode.config.get("materialized") == "ephemeral":
                c = engine.compile_node(sproject, snode)
                exp_names, exp_rows, _ = engine.run_tsql(c["sql"])
            else:
                exp_names, exp_rows = table_result(engine, engine.relation_for(sproject, snode))
        except DojoError as e:
            return {"passed": False, "log": log, "items": [{"ok": False, "text": "Internal problem: " + e.message}]}
        items += compare_results(exp_names, exp_rows, actual[0], actual[1], cmp.get("ordered", False))
    raw = user_files.get(target, "") if target else ""
    for chk in spec.get("checks") or []:
        items.append(run_check(chk, raw, checks_ctx))
    passed = all(i["ok"] for i in items) and bool(items)
    preview = None
    if actual:
        preview = {"columns": list(actual[0]), "rows": [[py_value(v) for v in r] for r in actual[1][:50]],
                   "total": len(actual[1])}
    return {"passed": passed, "items": items, "log": log, "preview": preview}


def run_check(chk, raw, ctx):
    msg = chk.get("message")
    results = ctx["results"]
    project = ctx["project"]
    if "uses" in chk:
        pats = as_list(chk["uses"])
        ok = any(norm_code(p) in norm_code(raw) for p in pats)
        return {"ok": ok, "text": msg or f"Uses {pats[0]}"}
    if "not_uses" in chk:
        pats = as_list(chk["not_uses"])
        ok = not any(norm_code(p) in norm_code(raw) for p in pats)
        return {"ok": ok, "text": msg or f"Doesn't use {pats[0]}"}
    if "matches" in chk:
        ok = re.search(chk["matches"], raw, re.I | re.S) is not None
        return {"ok": ok, "text": msg or f"Matches {chk['matches']}"}
    if "materialized" in chk:
        model = chk.get("model")
        n = project.model(model) if model else None
        got = n.config.get("materialized") if n else None
        return {"ok": got == chk["materialized"], "text": msg or f"{model} is materialized as {chk['materialized']} (yours: {got})"}
    if "config" in chk:
        n = project.model(chk["model"])
        want = chk["config"]
        ok = n is not None and all(str(n.config.get(k)).lower() == str(v).lower() or as_list(n.config.get(k)) == as_list(v)
                                   for k, v in want.items())
        return {"ok": ok, "text": msg or f"{chk['model']} has config {want}"}
    if "test_passes" in chk or "test_fails" in chk:
        want = "pass" if "test_passes" in chk else "fail"
        pat = chk.get("test_passes") or chk.get("test_fails")
        found = [r for name, r in results.items() if r["kind"] == "test" and re.fullmatch(pat, name)]
        if not found:
            return {"ok": False, "text": msg or f"A test matching {pat} exists and {'passes' if want == 'pass' else 'fails'} (no such test found)"}
        ok = all(r["status"] == want for r in found)
        return {"ok": ok, "text": msg or f"Test {found[0]['name']} {'passes' if want == 'pass' else 'fails'}"}
    if "tests_min" in chk:
        tests = [r for r in results.values() if r["kind"] == "test" and (not chk.get("on") or chk["on"] in r["name"])]
        ok = len(tests) >= int(chk["tests_min"])
        return {"ok": ok, "text": msg or f"At least {chk['tests_min']} tests (you have {len(tests)})"}
    if "all_tests_pass" in chk:
        bad = [r["name"] for r in results.values() if r["kind"] == "test" and r["status"] not in ("pass", "warn")]
        return {"ok": not bad, "text": msg or ("All tests pass" if not bad else "Failing: " + ", ".join(bad[:3]))}
    if "compiled_contains" in chk:
        model = chk["model"]
        run_i = chk.get("run", -1)
        runs = ctx["runs"]
        r = runs[run_i].get(model) if runs else None
        comp = (r or {}).get("compiled", "")
        ok = all(norm_code(p) in norm_code(comp) for p in as_list(chk["compiled_contains"]))
        return {"ok": ok, "text": msg or f"Compiled SQL contains {chk['compiled_contains']}"}
    if "compiled_not_contains" in chk:
        model = chk["model"]
        r = ctx["runs"][chk.get("run", -1)].get(model) if ctx["runs"] else None
        comp = (r or {}).get("compiled", "")
        ok = not any(norm_code(p) in norm_code(comp) for p in as_list(chk["compiled_not_contains"]))
        return {"ok": ok, "text": msg or f"Compiled SQL doesn't contain {chk['compiled_not_contains']}"}
    if "incremental_run" in chk:
        model = chk["model"]
        runs = ctx["runs"]
        r = runs[-1].get(model) if runs else None
        ok = bool(r and r.get("incremental_run"))
        return {"ok": ok, "text": msg or f"The second run of {model} was incremental"}
    if "row_count" in chk:
        model = chk["model"]
        r = results.get(model)
        return {"ok": bool(r) and r.get("rows") == chk["row_count"], "text": msg or f"{model} has {chk['row_count']} rows"}
    if "depends_on" in chk:
        n = project.model(chk["model"])
        deps = [project.nodes[d].name for d in (n.depends_on if n else []) if d in project.nodes]
        want = as_list(chk["depends_on"])
        ok = all(w in deps for w in want)
        return {"ok": ok, "text": msg or f"{chk['model']} depends on {', '.join(want)}"}
    return {"ok": False, "text": f"Unknown check: {chk}"}


# --------------------------------------------------------------------------- API (JSON in/out)

ENGINE = None


def get_engine():
    global ENGINE
    if ENGINE is None:
        ENGINE = Engine()
    return ENGINE


def api_init(p):
    e = get_engine()
    e.init_bronze(p["bronze"])
    return {"ok": True, "tables": [t["name"] for t in p["bronze"]], "duckdb": duckdb.__version__,
            "sqlglot": sqlglot.__version__, "jinja2": jinja2.__version__}


def api_compile(p):
    """Live compile of one file. Builds nothing; uses whatever is in the database."""
    e = get_engine()
    project = Project(p["files"], p.get("vars"))
    path = p["path"]
    node = project.node_for_path(path)
    if path.startswith("macros/"):
        e.make_env(project, None, False, {"refs": [], "sources": [], "config": {}})
        return {"ok": True, "kind": "macro", "sql": "", "message": "Macros compile when a model calls them."}
    if node is None:
        return {"ok": True, "kind": "other", "sql": ""}
    e.parse(project)
    c = e.compile_node(project, node, execute=True)
    issues = lint_tsql(c["sql"], node.kind == "model") if node.kind == "model" else []
    rel = e.relation_for(project, node, c["macros"]) if node.kind == "model" else None
    return {"ok": True, "kind": node.kind, "sql": c["sql"], "refs": c["refs"],
            "sources": [".".join(s) for s in c["sources"]], "config": jsonable(c["config"]),
            "lint": issues, "relation": rel.short() if rel else None,
            "ddl": e.ddl_preview(node, rel, c["sql"]) if rel else ""}


def api_preview(p):
    """Build what the file needs, then show its rows."""
    e = get_engine()
    project = Project(p["files"], p.get("vars"))
    path = p["path"]
    node = project.node_for_path(path)
    limit = int(p.get("limit", 100))
    if p.get("reset", True):
        e.reset()
    if node is None or node.kind not in ("model", "test"):
        out = e.build(project, None, "build")
        return {"ok": out["ok"], "log": out["log"], "results": out["results"]}
    e.parse(project)
    ups = [project.nodes[d].name for d in node.depends_on if d in project.nodes and project.nodes[d].kind in ("model", "seed")]
    log = []
    if ups:
        sel = " ".join("+" + u for u in ups)
        out = e.build(project, sel, "build", kinds=("seed", "model"))
        log = out["log"]
        bad = [r for r in out["results"] if r["status"] == "error"]
        if bad:
            return {"ok": False, "log": log, "error": bad[0]["error"], "upstream": bad[0]["name"]}
        project = Project(p["files"], p.get("vars"))
        e.parse(project)
        node = project.node_for_path(path)
    if node.kind == "test":
        failures, sql, sample = e.run_test(project, node)
        return {"ok": True, "kind": "test", "sql": sql, "failures": failures, "columns": sample["columns"], "rows": sample["rows"], "log": log}
    c = e.compile_node(project, node)
    issues = lint_tsql(c["sql"], True)
    errs = [x for x in issues if x["level"] == "error"]
    rel = e.relation_for(project, node, c["macros"])
    base = {"sql": c["sql"], "lint": issues, "log": log, "relation": rel.short(),
            "ddl": e.ddl_preview(node, rel, c["sql"]), "config": jsonable(c["config"]), "kind": "model"}
    if errs:
        x = errs[0]
        return {**base, "ok": False, "error": {"message": "SQL Server would reject this: " + x["message"],
                                               "hint": x["hint"], "line": x.get("line"), "kind": "tsql", "path": path}}
    names, rows, duck = e.run_tsql(c["sql"])
    return {**base, "ok": True, "duck": duck, "columns": names,
            "rows": [[py_value(v) for v in r] for r in rows[:limit]], "total": len(rows)}


def api_command(p):
    """A dbt-like command line: dbt build|run|test|seed|compile|ls [-s sel] [--full-refresh] [--vars '{...}']"""
    import shlex
    e = get_engine()
    try:
        argv = shlex.split(p["cmd"])
    except ValueError as ex:
        return {"ok": False, "log": [f"Couldn't read that command: {ex}"]}
    if argv and argv[0] == "dbt":
        argv = argv[1:]
    if not argv:
        return {"ok": False, "log": ["Try: dbt build, dbt run -s my_model, dbt test, dbt ls"]}
    cmd = argv[0]
    sel, full, vars_ = None, False, {}
    i = 1
    while i < len(argv):
        a = argv[i]
        if a in ("-s", "--select", "-m", "--models"):
            parts = []
            i += 1
            while i < len(argv) and not argv[i].startswith("-"):
                parts.append(argv[i])
                i += 1
            sel = " ".join(parts)
            continue
        if a == "--full-refresh":
            full = True
        elif a == "--vars":
            i += 1
            try:
                vars_ = yaml.safe_load(argv[i]) or {}
            except Exception:
                return {"ok": False, "log": ["--vars needs YAML/JSON, e.g. --vars '{stale_after_days: 60}'"]}
        else:
            return {"ok": False, "log": [f"Unknown option {a}. Supported: -s/--select, --full-refresh, --vars"]}
        i += 1
    if p.get("reset"):
        e.reset()
    if cmd == "ls" or cmd == "list":
        project = Project(p["files"], vars_)
        e.parse(project)
        ids = e.select(project, sel, ("seed", "model", "test")) if sel else set(project.nodes)
        lines = [f"{project.nodes[u].kind}  {project.nodes[u].name}" for u in e.toposort(project, ids)]
        lines += [f"source  {a}.{b}" for a, b in project.sources] if not sel else []
        return {"ok": True, "log": lines or ["(nothing)"]}
    if cmd == "debug":
        return {"ok": True, "log": ["Connection test: OK (simulated SQL Server, running in your browser)",
                                    f"  target: dev  type: sqlserver  database: {DATABASE}  schema: dbo",
                                    f"  duckdb {duckdb.__version__}, sqlglot {sqlglot.__version__}, jinja2 {jinja2.__version__}"]}
    if cmd not in ("build", "run", "test", "seed", "compile"):
        return {"ok": False, "log": [f"'{cmd}' isn't supported here. Try build, run, test, seed, compile, ls, debug."]}
    project = Project(p["files"], vars_, full_refresh=full)
    out = e.build(project, sel, cmd)
    if cmd == "compile":
        for r in out["results"]:
            if r.get("compiled"):
                out["log"].append("")
                out["log"].append(f"-- {r['name']} (compiled)")
                out["log"].extend(r["compiled"].strip().split("\n"))
    return out


def api_query(p):
    e = get_engine()
    names, rows, duck = e.run_tsql(p["sql"], p.get("limit", 200))
    return {"ok": True, "columns": names, "rows": [[py_value(v) for v in r] for r in rows], "duck": duck,
            "lint": lint_tsql(p["sql"], False)}


def api_dag(p):
    e = get_engine()
    project = Project(p["files"], p.get("vars"))
    errs = e.parse(project)
    nodes = [n.to_dict() for n in project.nodes.values()] + [s.to_dict() for s in project.sources.values()]
    return {"ok": True, "nodes": nodes, "errors": [x.to_dict() for x in errs]}


def api_check(p):
    return check_exercise(get_engine(), p)


def api_zip(p):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, text in sorted(p["files"].items()):
            z.writestr(f"{p.get('folder', 'dojo_project')}/{path}", text)
    return {"ok": True, "base64": base64.b64encode(buf.getvalue()).decode()}


def jsonable(x):
    return json.loads(json.dumps(x, default=str))


API = {"init": api_init, "compile": api_compile, "preview": api_preview, "command": api_command,
       "query": api_query, "dag": api_dag, "check": api_check, "zip": api_zip}


def handle(method, payload_json):
    """Entry point from JavaScript: JSON string in, JSON string out. Never raises."""
    try:
        payload = json.loads(payload_json) if payload_json else {}
        out = API[method](payload)
    except DojoError as e:
        out = {"ok": False, "error": e.to_dict()}
    except duckdb.Error as e:
        out = {"ok": False, "error": get_engine()._db_error(e).to_dict()}
    except Exception as e:
        out = {"ok": False, "error": {"message": f"{type(e).__name__}: {e}", "kind": "internal",
                                      "trace": traceback.format_exc()[-1500:]}}
    return json.dumps(out, default=str)
