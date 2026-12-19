---
title: Incremental models
minutes: 5
exercises: [c10-incremental]
quiz:
  - q: "When is is_incremental() true?"
    choices: ["Always for incremental models", "When the model is incremental, its table already exists, and it's not a --full-refresh", "Only on the first run", "When there are new rows"]
    answer: 1
    explain: On the first run there's no table, so it's false and the whole query runs.
  - q: "What is {{ this }}?"
    choices: ["The current database", "The model's own existing table", "The upstream model", "A Python keyword"]
    answer: 1
    explain: "Use it to ask: what's the newest thing I already have?"
  - q: What does unique_key do?
    choices: ["Adds a primary key constraint", "New rows with a key that already exists replace the old row instead of duplicating it", "Makes the build faster", "Sorts the table"]
    answer: 1
    explain: Without unique_key, incremental runs just append.
  - q: "You changed the logic of an incremental model. Old rows were built with the old logic. What do you run?"
    choices: ["dbt run", "dbt build --full-refresh -s my_model", "dbt test", "Nothing"]
    answer: 1
    explain: Incremental runs only touch new rows. A full refresh rebuilds everything with the new logic.
---
A table that's expensive to rebuild, where most rows don't change: **process only what's new**.

```sql
{{ config(materialized='incremental', unique_key='user_guid') }}

select user_guid, account_name, job_title, changed_at
from {{ ref('stg_ad_users') }}

{% if is_incremental() %}
where changed_at > (select max(changed_at) from {{ this }})
{% endif %}
```

## How it plays out

**First run** (no table yet): `is_incremental()` is false, so the full SELECT builds the table.

**Later runs**: the `where` kicks in. Only rows newer than the newest one already in the table are selected, then:

- **no `unique_key`**: they're **appended**
- **with `unique_key`**: rows with a matching key are **replaced**, others inserted

dbt-sqlserver supports the `append`, `delete+insert` and `merge` strategies (`incremental_strategy` config).

## Gotchas

- **Late-arriving data**: if rows can show up with an older timestamp, a strict `>` misses them. Common fix: look back a bit, e.g. `> dateadd(day, -3, (select max(...) from {{ this }}))`, and rely on `unique_key` to de-duplicate.
- **Logic changes** don't rewrite old rows. Run with `--full-refresh`.
- **New columns**: see the `on_schema_change` config (`ignore`, `append_new_columns`, `sync_all_columns`, `fail`).
- Make the filter column **indexed** (or a clustered columnstore) on big tables, or every run scans everything to find `max()`.

## When not to

Small tables. If a full rebuild takes seconds, a `table` is simpler and can't drift.
