"""Run with: python3 -m pytest tests/ (needs: pip install jinja2 duckdb sqlglot pyyaml pytz pytest)

Checks the engine on its own, and that every exercise's solution passes and its
starter fails, using the same file assembly as the app (js/content.js)."""
import json
import os
import sys

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import dojo_engine as de  # noqa: E402

CONTENT = os.path.join(ROOT, "content")


def read(*p):
    with open(os.path.join(CONTENT, *p), encoding="utf-8") as f:
        return f.read()


COURSE = yaml.safe_load(read("course.yml"))


@pytest.fixture(scope="module")
def engine():
    e = de.Engine()
    e.init_bronze([{"name": t["name"], "csv": read(t["file"]), "types": t.get("types")} for t in COURSE["bronze"]])
    de.ENGINE = e
    return e


def exercise_files(ex, code):
    files = {p: read("library", p) for p in COURSE["core"]}
    for p in ex.get("include") or []:
        files[p] = read("library", p)
    files.update(ex.get("files") or {})
    files[ex["edit"]] = code
    return files


def solution_of(ex):
    if ex.get("solution_from_library"):
        return read("library", ex["solution_from_library"])
    return ex["solution"]


def spec_for(ex, code):
    return {"files": exercise_files(ex, code), "solution_files": exercise_files(ex, solution_of(ex)),
            "edit": ex["edit"], "compare": ex.get("compare"), "checks": ex.get("checks"),
            "steps": ex.get("steps"), "vars": ex.get("vars")}


EXERCISES = [yaml.safe_load(read("exercises", f"{x}.yml")) for x in COURSE["exercises"]]


@pytest.mark.parametrize("ex", EXERCISES, ids=[x["id"] for x in EXERCISES])
def test_solution_passes(engine, ex):
    out = de.check_exercise(engine, spec_for(ex, solution_of(ex)))
    assert out["passed"], json.dumps(out["items"], indent=1, default=str) + "\n" + "\n".join(out.get("log") or [])


@pytest.mark.parametrize("ex", EXERCISES, ids=[x["id"] for x in EXERCISES])
def test_starter_fails(engine, ex):
    out = de.check_exercise(engine, spec_for(ex, ex["starter"]))
    assert not out["passed"], out["items"]


def test_full_library_builds(engine):
    files = {p: read("library", p) for p in COURSE["core"]}
    for p in ["models/staging/stg_ad_users.sql", "models/staging/stg_ad_group_members.sql"]:
        files[p] = read("library", p)
    engine.reset()
    out = de.Engine.build(engine, de.Project(files))
    assert out["ok"], "\n".join(out["log"])


def call(method, payload):
    return json.loads(de.handle(method, json.dumps(payload)))


def base_files():
    files = {p: read("library", p) for p in COURSE["core"]}
    files["models/staging/stg_ad_users.sql"] = read("library", "models/staging/stg_ad_users.sql")
    return files


def test_lint_rejects_limit_and_order_by(engine):
    f = base_files()
    f["models/x.sql"] = "select account_name from {{ ref('stg_ad_users') }} order by account_name"
    out = call("preview", {"files": f, "path": "models/x.sql"})
    assert not out["ok"] and "ORDER BY" in out["error"]["message"]
    f["models/x.sql"] = "select account_name from {{ ref('stg_ad_users') }} limit 5"
    out = call("preview", {"files": f, "path": "models/x.sql"})
    assert not out["ok"] and "LIMIT" in out["error"]["message"]
    f["models/x.sql"] = "select top 5 account_name from {{ ref('stg_ad_users') }} order by account_name"
    out = call("preview", {"files": f, "path": "models/x.sql"})
    assert out["ok"], out
    assert len(out["rows"]) == 5


def test_unnamed_column(engine):
    f = base_files()
    f["models/x.sql"] = "select count(*) from {{ ref('stg_ad_users') }}"
    out = call("preview", {"files": f, "path": "models/x.sql"})
    assert not out["ok"] and "no name" in out["error"]["message"]


def test_ephemeral_and_dispatch(engine):
    f = base_files()
    f["models/e.sql"] = "{{ config(materialized='ephemeral') }}\nselect account_name, department from {{ ref('stg_ad_users') }}"
    f["models/m.sql"] = "with x as (select * from {{ ref('e') }})\nselect {{ greet() }} as g, count(*) as n from x"
    f["macros/greet.sql"] = ("{% macro greet() %}{{ adapter.dispatch('greet')() }}{% endmacro %}\n"
                             "{% macro default__greet() %}'default'{% endmacro %}\n"
                             "{% macro sqlserver__greet() %}'sqlserver'{% endmacro %}")
    out = call("preview", {"files": f, "path": "models/m.sql"})
    assert out["ok"], out
    assert "__dbt__cte__e" in out["sql"]
    assert out["rows"] == [["sqlserver", 190]]


def test_command_build_and_ls(engine):
    f = base_files()
    out = call("command", {"files": f, "cmd": "dbt build", "reset": True})
    assert out["ok"], out["log"]
    assert any("OK created sql view model dbo.stg_ad_users" in l for l in out["log"])
    out = call("command", {"files": f, "cmd": "dbt ls -s +stg_ad_users"})
    assert "seed  department_map" in out["log"]


def test_failing_test_skips_downstream(engine):
    f = base_files()
    f["models/staging/_s.yml"] = "version: 2\nmodels:\n  - name: stg_ad_users\n    columns:\n      - name: department\n        data_tests: [not_null]\n"
    f["models/down.sql"] = "select count(*) as n from {{ ref('stg_ad_users') }}"
    out = call("command", {"files": f, "cmd": "dbt build", "reset": True})
    st = {r["name"]: r["status"] for r in out["results"]}
    assert st["not_null_stg_ad_users_department"] == "fail"
    assert st["down"] == "skipped"


def test_custom_generic_test_and_star(engine):
    f = base_files()
    f["macros/t.sql"] = "{% test is_lower(model, column_name) %}\nselect * from {{ model }} where {{ column_name }} <> lower({{ column_name }}) collate Latin1_General_CS_AS\n{% endtest %}"
    f["models/s.sql"] = "select {{ dbt_utils.star(ref('stg_ad_users'), except=['loaded_at']) }} from {{ ref('stg_ad_users') }}"
    f["models/_m.yml"] = "version: 2\nmodels:\n  - name: s\n    columns:\n      - name: account_name\n        data_tests: [is_lower]\n"
    out = call("command", {"files": f, "cmd": "dbt build -s +s", "reset": True})
    names = {r["name"]: r for r in out["results"]}
    assert "is_lower_s_account_name" in names, out["log"]


def test_string_concat_and_apply(engine):
    out = call("query", {"sql": "select top 1 sAMAccountName + '@' + 'x' as a from bronze.raw_ad_users order by sAMAccountName"})
    assert out["ok"], out
    assert out["rows"][0][0].endswith("@x")


def test_jinja_syntax_error_has_line(engine):
    f = base_files()
    f["models/x.sql"] = "select 1 as a\n{% if true %}\nfrom x"
    out = call("compile", {"files": f, "path": "models/x.sql"})
    assert not out["ok"] and out["error"]["line"]
    assert "endif" in (out["error"]["hint"] or "")


def test_failing_singular_test_skips_downstream(engine):
    f = base_files()
    f["tests/t.sql"] = "select * from {{ ref('stg_ad_users') }} where department is null"
    f["models/down.sql"] = "select count(*) as n from {{ ref('stg_ad_users') }}"
    f["models/staging/_s.yml"] = "version: 2\nmodels:\n  - name: stg_ad_users\n    columns:\n      - name: user_guid\n        data_tests: [unique]\n"
    out = call("command", {"files": f, "cmd": "dbt build", "reset": True})
    st = {r["name"]: r["status"] for r in out["results"]}
    assert st["t"] == "fail" and st["down"] == "skipped"
    assert st["unique_stg_ad_users_user_guid"] == "pass"  # sibling tests still run
    f["tests/t.sql"] = "{{ config(severity='warn') }}\n" + f["tests/t.sql"]
    out = call("command", {"files": f, "cmd": "dbt build", "reset": True})
    st = {r["name"]: r["status"] for r in out["results"]}
    assert st["t"] == "warn" and st["down"] == "success"
