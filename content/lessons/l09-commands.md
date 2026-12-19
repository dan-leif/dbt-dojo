---
title: Commands and selectors
minutes: 4
exercises: [c12-capstone]
quiz:
  - q: "What does dbt build -s +mart_users do?"
    choices: ["Builds mart_users only", "Builds mart_users and everything upstream of it, with tests", "Builds everything downstream", "Deletes mart_users"]
    answer: 1
    explain: "+ before the name = include ancestors. After = descendants."
  - q: Which command loads CSVs from seeds/?
    choices: ["dbt load", "dbt seed", "dbt csv", "dbt import"]
    answer: 1
    explain: dbt seed (dbt build also does it).
  - q: What does --full-refresh do?
    choices: ["Clears the cache", "Rebuilds incremental models from scratch", "Re-installs packages", "Refreshes docs"]
    answer: 1
    explain: Incremental models normally only add new rows. --full-refresh rebuilds the whole table.
  - q: "How do you override a var for one run?"
    choices: ["Edit the model", "--vars '{stale_after_days: 60}'", "--set stale_after_days=60", "You can't"]
    answer: 1
    explain: --vars takes YAML or JSON and beats the values in dbt_project.yml.
---
## The everyday commands

| Command | Does |
|---|---|
| `dbt build` | seeds + models + tests (+ snapshots), in DAG order. **Use this most.** |
| `dbt run` | models only |
| `dbt test` | tests only |
| `dbt seed` | load CSVs |
| `dbt compile` | write compiled SQL to `target/compiled/`, run nothing |
| `dbt ls` | list what a selector matches |
| `dbt deps` | install packages |
| `dbt docs generate` / `serve` | the docs site + lineage graph |
| `dbt debug` | check the connection |

## Selectors: -s / --select

| Selector | Picks |
|---|---|
| `-s stg_ad_users` | that model |
| `-s +mart_x` | it and all **upstream** |
| `-s stg_ad_users+` | it and all **downstream** |
| `-s +mart_x+` | both directions |
| `-s path:models/staging` | a folder |
| `-s tag:nightly` | models with `tags: ['nightly']` |
| `-s a b` | union |

Typical loop while editing one model: `dbt build -s +my_model`.

## Flags you'll use

- `--full-refresh`: rebuild incremental models from scratch
- `--vars '{key: value}'`: override `var()`
- `--target prod`: use a different connection from profiles.yml

## Try it

Open the **Scratch** tab: it has a dbt terminal. Try `dbt build`, `dbt ls -s +stg_ad_users`, `dbt compile -s stg_ad_users`, `dbt test`, `dbt build --vars '{stale_after_days: 30}'`.
