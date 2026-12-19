---
title: Snapshots (history, SCD type 2)
minutes: 3
quiz:
  - q: What problem do snapshots solve?
    choices: ["Backups", "Keeping history of rows that get overwritten in the source", "Speeding up queries", "Testing"]
    answer: 1
    explain: If AD overwrites a user's department, a snapshot remembers the old value and when it changed.
  - q: Which columns does dbt add to a snapshot table?
    choices: ["created_at, updated_at", "dbt_valid_from, dbt_valid_to (plus dbt_scd_id, dbt_updated_at)", "version, is_current", "None"]
    answer: 1
    explain: "dbt_valid_to is null for the current version of each row."
  - q: "Which strategy uses a 'last changed' column like whenChanged?"
    choices: ["timestamp", "check", "merge", "append"]
    answer: 0
    explain: The check strategy compares the listed columns instead, for sources without a reliable timestamp.
---
Bronze data is a **current picture**: when someone moves from Sales to Finance, yesterday's row is gone. A **snapshot** keeps history.

```yaml
# snapshots/users_snapshot.yml  (dbt 1.9+ style)
snapshots:
  - name: users_snapshot
    relation: source('ad', 'raw_ad_users')
    config:
      unique_key: objectGUID
      strategy: timestamp
      updated_at: whenChanged
```

Every `dbt snapshot` (or `dbt build`) compares the source with the snapshot table:

| objectGUID | department | dbt_valid_from | dbt_valid_to |
|---|---|---|---|
| e90b... | Sales | 2025-03-01 | 2026-11-02 |
| e90b... | Finance | 2026-11-02 | *null* (current) |

## Strategies

- **timestamp**: a row changed if `updated_at` is newer. Cheap, needs a trustworthy column.
- **check**: a row changed if any of `check_cols` differ. For sources with no timestamp.

## Tips

- Snapshot **raw** data (sources), then build models on top, because you can't re-create history later.
- Run it on a schedule, usually daily. History only exists from the day you start.
- Query "as of" a date: `where '2026-06-01' >= dbt_valid_from and ('2026-06-01' < dbt_valid_to or dbt_valid_to is null)`.

This app explains snapshots but doesn't run them; try one in your dbt-demo repo.
