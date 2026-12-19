---
title: "Materializations: view, table, ephemeral"
minutes: 4
exercises: [c03-materialized]
quiz:
  - q: What does dbt build if you don't configure anything?
    choices: ["A table", "A view", "Nothing", "An indexed view"]
    answer: 1
    explain: View is the default materialization.
  - q: "Which is best for a heavy mart that dashboards read all day?"
    choices: ["view", "table", "ephemeral"]
    answer: 1
    explain: A table does the work once per build; reads are fast. A view re-runs the query on every read.
  - q: What is an ephemeral model?
    choices: ["A temp table", "A model that isn't created at all; dbt pastes it into downstream models as a CTE", "A view that expires", "A model that runs only once"]
    answer: 1
    explain: Ephemeral models are reusable chunks of SQL that never exist in the database.
  - q: "Where can you set materialized?"
    choices: ["Only in dbt_project.yml", "Only in config() in the model", "dbt_project.yml (folders), a .yml file, or config() in the model, with the most specific winning"]
    answer: 2
    explain: Config is layered. The model's own config() beats YAML, which beats folder defaults.
---
A **materialization** is *how* dbt persists your SELECT.

| | What dbt creates | Build cost | Read cost | Use for |
|---|---|---|---|---|
| `view` (default) | `CREATE VIEW` | ~0 | query runs each read | staging, light logic |
| `table` | a new table, swapped in | full query each build | fast | marts, heavy joins |
| `incremental` | a table, then only new/changed rows | small after the first run | fast | big, append-y data |
| `ephemeral` | nothing: pasted as a CTE | 0 | as part of its children | small reusable bits |

## Setting it

In the model (most specific, wins):

```sql
{{ config(materialized='table') }}
select ...
```

For a whole folder, in `dbt_project.yml`:

```yaml
models:
  dojo:
    staging:
      +materialized: view
    marts:
      +materialized: table
```

The `+` means "this is a config, not a sub-folder name".

## What dbt-sqlserver actually does for a table

You won't see this in your model, but it's roughly:

```sql
CREATE VIEW dbo.my_model__dbt_tmp_vw AS <your select>;
SELECT * INTO dbo.my_model__dbt_tmp FROM dbo.my_model__dbt_tmp_vw;
DROP VIEW dbo.my_model__dbt_tmp_vw;
-- then rename the old table away and the new one into place
```

Because of that view step, the SQL Server rules for **views** apply to *every* model: no `ORDER BY` without `TOP`, and every column needs a unique name. This app checks both.

## Ephemeral

```sql
-- models/intermediate/enabled_users.sql
{{ config(materialized='ephemeral') }}
select * from {{ ref('stg_ad_users') }} where is_enabled = 1
```

A model that refs it gets `with __dbt__cte__enabled_users as (...)` pasted at the top. Nothing is created in the database, so you can't query it directly.
