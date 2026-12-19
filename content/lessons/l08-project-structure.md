---
title: Project structure and config
minutes: 4
quiz:
  - q: What belongs in a staging model?
    choices: ["Joins across many entities and business logic", "One source table: rename, cast, light cleaning", "Dashboard-ready aggregates", "Tests"]
    answer: 1
    explain: Staging is 1:1 with a source table. Joins and business logic come later.
  - q: "What does the + mean in +materialized: table in dbt_project.yml?"
    choices: ["Add to the existing value", "It's a config, not a sub-folder", "Required setting", "Applies to tests only"]
    answer: 1
    explain: Without +, dbt would read materialized as a folder name.
  - q: "With target schema dbo and +schema: marts, what schema does dbt use by default?"
    choices: ["marts", "dbo", "dbo_marts", "marts_dbo"]
    answer: 2
    explain: dbt joins them as <target_schema>_<custom>. Override generate_schema_name to change that.
  - q: Where is the database connection (server, login) configured?
    choices: ["dbt_project.yml", "profiles.yml", "sources.yml", "In each model"]
    answer: 1
    explain: profiles.yml holds connections, usually outside the repo so secrets aren't committed.
---
## The usual layers

```
models/
  staging/        stg_*   one per source table: rename, cast, clean. Views.
  intermediate/   int_*   joins and reusable logic. Often tables or ephemeral.
  marts/          fct_* / dim_* / mart_*   what people query. Tables.
```

Your dbt-demo repo uses exactly this: *clean → connect → answer*.

## The project files

| File | What it holds |
|---|---|
| `dbt_project.yml` | project name, folder paths, **vars**, folder-level **configs** |
| `profiles.yml` | **connections** (server, database, schema, auth). Usually in `~/.dbt/`, not git |
| `packages.yml` | packages for `dbt deps` |
| `models/**/*.yml` | sources, descriptions, tests, model configs |

## Config is layered (most specific wins)

1. `dbt_project.yml` folder defaults: `+materialized: view`
2. A model's entry in a `.yml` file: `config: {materialized: table}`
3. The model's own `{{ config(...) }}`

## Schemas

- Every model goes into the **target schema** from your profile (e.g. `dbo`, or `dbt_yourname` in dev).
- `+schema: marts` makes it `dbo_marts` by default. dbt **appends**, so two developers never collide.
- Want exactly `marts` instead? Override the macro `generate_schema_name`. Your dbt-demo repo does.

## Targets: dev vs prod

`profiles.yml` can hold several **targets** (connections). `dbt build --target prod`. In Jinja, `{{ target.name }}` and `{{ target.schema }}` tell you where you are.

## Naming conventions

- Plural or singular, pick one. `stg_<source>__<table>` is common in bigger projects.
- One `.yml` per folder (`_staging.yml`) with tests and docs for those models.
