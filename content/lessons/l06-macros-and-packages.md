---
title: Macros and packages
minutes: 5
exercises: [c06-macro, c07-macro-filetime, c11-surrogate-key]
quiz:
  - q: What does a macro return?
    choices: ["A table", "Text (usually a piece of SQL) that's pasted where it's called", "A number", "A Python object"]
    answer: 1
    explain: Macros are text generators. The output replaces the {{ my_macro(...) }} call.
  - q: Where do macros live?
    choices: ["models/", "macros/", "seeds/", "Anywhere in a model file"]
    answer: 1
    explain: "Files in macros/, each holding one or more {% macro %} blocks."
  - q: "What's adapter.dispatch('x') for?"
    choices: ["Running macros in parallel", "Choosing a database-specific version, e.g. sqlserver__x over default__x", "Sending email", "Calling a stored procedure"]
    answer: 1
    explain: "One macro name, different SQL per database. dbt picks <adapter>__x, falling back to default__x."
  - q: How do you install a package like dbt_utils?
    choices: ["pip install", "List it in packages.yml and run dbt deps", "Copy files into models/", "It's built in"]
    answer: 1
    explain: dbt deps downloads packages into dbt_packages/.
---
## A macro is a function that writes SQL

```sql
-- macros/clean_text.sql
{% macro clean_text(column_name) -%}
    nullif(trim({{ column_name }}), '')
{%- endmacro %}
```

```sql
-- in a model
select {{ clean_text('displayName') }} as display_name
-- compiles to
select nullif(trim(displayName), '') as display_name
```

Note the quotes: `clean_text('displayName')` passes the **text** `displayName`. Without quotes, Jinja would look for a Jinja variable called `displayName`.

## When to write one

- The same tricky expression in 3+ places (FILETIME conversion, bit flags, DN cleanup).
- Logic you want tested once and reused.
- Not for everything: SQL that's easy to read inline should stay inline.

## Macros can call macros, take defaults, use if/for

```sql
{% macro has_flag(column_name, bit) -%}
    (({{ column_name }} & {{ bit }}) <> 0)
{%- endmacro %}

{% macro as_bit(condition) -%}
    cast(case when {{ condition }} then 1 else 0 end as bit)
{%- endmacro %}

-- {{ as_bit(has_flag('userAccountControl', 2)) }} as is_disabled
```

## One macro, many databases: adapter.dispatch

```sql
{% macro bool_type() %}{{ adapter.dispatch('bool_type')() }}{% endmacro %}
{% macro default__bool_type() %}boolean{% endmacro %}
{% macro sqlserver__bool_type() %}bit{% endmacro %}
```

On SQL Server, dbt picks `sqlserver__bool_type`. Your dbt-demo repo uses this to run the same models on DuckDB and SQL Server.

## Packages

Other people's macros (and models), installed with `dbt deps`:

```yaml
# packages.yml
packages:
  - package: dbt-labs/dbt_utils
    version: [">=1.0.0", "<2.0.0"]
```

Popular dbt_utils macros:

- `dbt_utils.generate_surrogate_key(['a', 'b'])`: a hashed key from columns
- `dbt_utils.star(ref('x'), except=['col'])`: all columns but some
- `dbt_utils.get_column_values(ref('x'), 'col')`: query distinct values at compile time
- tests like `unique_combination_of_columns`, `expression_is_true`

For SQL Server, the **tsql-utils** package adds SQL Server versions of some dbt_utils macros.
