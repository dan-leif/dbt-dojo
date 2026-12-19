## Model basics

```sql
{{ config(materialized='table') }}       -- view | table | incremental | ephemeral

with users as (
    select * from {{ ref('stg_ad_users') }}
),
raw as (
    select * from {{ source('ad', 'raw_ad_users') }}
)
select ...
```

## Config options you'll use

```sql
{{ config(
    materialized='incremental',
    unique_key='user_guid',             -- or ['a', 'b']
    incremental_strategy='delete+insert',
    schema='marts',                     -- becomes dbo_marts by default
    alias='users',                      -- table name if not the file name
    tags=['nightly']
) }}
```

## Jinja

```sql
{# comment, not in compiled SQL #}
{% set depts = ['Finance', 'HR', 'IT'] %}
{% set days = var('stale_after_days', 90) %}

{% if target.name == 'dev' %} ... {% endif %}

{% for d in depts %}
  sum(case when department = '{{ d }}' then 1 else 0 end) as {{ d | lower }}_n
  {{- ',' if not loop.last }}
{% endfor %}

{{ 'Abc' | lower }}  {{ my_list | join(', ') }}  {{ s | replace('a', 'b') }}
```

## Macros

```sql
-- macros/clean_text.sql
{% macro clean_text(col) -%}
    nullif(trim({{ col }}), '')
{%- endmacro %}

-- with a default argument
{% macro days_since(col, as_of='getdate()') -%}
    datediff(day, {{ col }}, {{ as_of }})
{%- endmacro %}

-- per-database version
{% macro bool_type() %}{{ adapter.dispatch('bool_type')() }}{% endmacro %}
{% macro default__bool_type() %}boolean{% endmacro %}
{% macro sqlserver__bool_type() %}bit{% endmacro %}
```

## Incremental

```sql
{{ config(materialized='incremental', unique_key='id') }}
select ...
from {{ ref('stg_x') }}
{% if is_incremental() %}
where changed_at > (select max(changed_at) from {{ this }})
{% endif %}
```

## Tests (YAML)

```yaml
version: 2
models:
  - name: stg_ad_users
    description: One row per account.
    columns:
      - name: user_guid
        data_tests: [unique, not_null]
      - name: account_type
        data_tests:
          - accepted_values:
              arguments:
                values: ['person', 'service']
      - name: manager_guid
        data_tests:
          - relationships:
              arguments:
                to: ref('stg_ad_users')
                field: user_guid
              config:
                severity: warn
```

## Singular test

```sql
-- tests/assert_something.sql   (returns bad rows; 0 rows = pass)
select * from {{ ref('x') }} where amount < 0
```

## Sources

```yaml
sources:
  - name: ad
    schema: bronze
    tables:
      - name: raw_ad_users
```

## dbt_project.yml

```yaml
vars:
  stale_after_days: 90
models:
  dojo:
    staging:
      +materialized: view
    marts:
      +materialized: table
      +schema: marts
```

## Commands

```
dbt build                      dbt build -s +my_model
dbt run -s my_model+            dbt run -s path:models/marts
dbt test -s stg_ad_users       dbt seed
dbt compile -s my_model        dbt ls -s tag:nightly
dbt build --full-refresh       dbt build --vars '{days: 30}'
dbt build --target prod        dbt deps    dbt debug
dbt docs generate && dbt docs serve
```

## dbt_utils favourites

```sql
{{ dbt_utils.generate_surrogate_key(['a', 'b']) }} as row_key
select {{ dbt_utils.star(ref('x'), except=['loaded_at']) }} from {{ ref('x') }}
{% set values = dbt_utils.get_column_values(ref('x'), 'department') %}
```

## T-SQL reminders for dbt models

```sql
select top (10) ...                    -- not LIMIT
cast(case when ... then 1 else 0 end as bit) as is_x   -- no boolean
where is_x = 1                         -- not WHERE is_x
first_name + ' ' + last_name           -- or concat(first_name, ' ', last_name)
isnull(x, 0)   iif(a > b, 'y', 'n')   datediff(day, a, b)   dateadd(day, -30, getdate())
convert(varchar(10), some_date, 23)    -- yyyy-mm-dd
string_agg(name, ', ') within group (order by name)
-- no ORDER BY at the end of a model; every column needs a unique name
```
