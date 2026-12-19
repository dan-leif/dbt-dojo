---
title: Sources and seeds
minutes: 4
exercises: [c01-source, c04-seed]
quiz:
  - q: What's a source?
    choices: ["A model dbt builds", "A table dbt didn't build, declared in YAML so you can select from it", "A CSV file", "A database connection"]
    answer: 1
    explain: Sources are the raw tables someone else loads. You declare them once and use source() everywhere.
  - q: "How do you read the users table from a source named ad?"
    choices: ["{{ ref('raw_ad_users') }}", "{{ source('ad', 'raw_ad_users') }}", "select * from ad.raw_ad_users", "{{ ad.raw_ad_users }}"]
    answer: 1
    explain: "source() takes two arguments: the source name and the table name."
  - q: What's a good use for a seed?
    choices: ["Loading 10 million fact rows", "A small lookup that changes rarely, like a department mapping", "Storing passwords", "Replacing sources"]
    answer: 1
    explain: Seeds are small CSVs in your repo, version-controlled with the code. Not for big or sensitive data.
  - q: How do models read a seed?
    choices: ["{{ seed('department_map') }}", "{{ ref('department_map') }}", "{{ source('seeds', 'department_map') }}"]
    answer: 1
    explain: Once loaded, a seed is just another node in the DAG, so you use ref().
---
## Sources: tables dbt didn't make

Your bronze tables are loaded by something else. Declare them in YAML:

```yaml
# models/sources.yml
version: 2
sources:
  - name: ad            # what you call it in code
    schema: bronze      # where it really lives
    tables:
      - name: raw_ad_users
      - name: raw_ad_groups
```

Then in a model:

```sql
select * from {{ source('ad', 'raw_ad_users') }}
-- compiles to: select * from "dojo"."bronze"."raw_ad_users"
```

Why not just type `bronze.raw_ad_users`?

- Sources show up in the **lineage graph**, so you can see what depends on raw data.
- If the schema moves, you change **one** YAML line.
- You can **test** sources and check **freshness** (`dbt source freshness`).

## Seeds: small CSVs in your repo

A **seed** is a CSV in `seeds/`. `dbt seed` (or `dbt build`) loads it into a table.

```
seeds/department_map.csv
raw_value,department
fin,Finance
i.t.,IT
mktg,Marketing
```

Read it like a model: `{{ ref('department_map') }}`.

Good for small lookups that change through code review: mappings, country codes, test accounts to exclude. Not for big data, and never for anything secret (it's in git).

## The usual first layer

A **staging** model per source table: rename to readable columns, fix types, light cleaning, *no joins to other entities*. `stg_ad_users` is one.
