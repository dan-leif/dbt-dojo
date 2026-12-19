---
title: Models, ref() and the DAG
minutes: 4
exercises: [c02-ref]
quiz:
  - q: "What will the model in models/marts/user_counts.sql be called in the database?"
    choices: ["marts.sql", "user_counts", "model_1", "Whatever the CREATE statement says"]
    answer: 1
    explain: The file name (without .sql) is the model's name and, by default, the view or table name.
  - q: Why use ref() instead of typing dbo.stg_users?
    choices: ["It's faster SQL", "dbt learns the dependency and builds in the right order, with the right schema per environment", "It's required by SQL Server", "It caches the result"]
    answer: 1
    explain: ref() is how dbt draws the DAG, and it swaps in dev or prod schemas automatically.
  - q: "Model B has {{ ref('A') }}. Model C has {{ ref('B') }}. What order does dbt build them in?"
    choices: ["A, B, C", "C, B, A", "Alphabetical", "All at once in any order"]
    answer: 0
    explain: Parents before children. dbt sorts the DAG so everything a model needs exists first.
  - q: "Can a model ref() a model that refs it back?"
    choices: ["Yes", "No, that's a cycle and dbt refuses"]
    answer: 1
    explain: The graph must have no cycles (that's the A in DAG, acyclic).
---
## A model is a file

```sql
-- models/marts/department_headcount.sql
select department, count(*) as user_count
from {{ ref('stg_ad_users') }}
group by department
```

- File name = model name = view/table name (`department_headcount`).
- One `SELECT`. No `CREATE`, no `INSERT`, no trailing `;`. dbt adds those.
- Folders (`staging/`, `marts/`) are for you and for configuration; names must still be unique across the project.

## ref(): the heart of dbt

`{{ ref('stg_ad_users') }}` does two things:

1. **At compile time** it becomes the real name, e.g. `"dojo"."dbo"."stg_ad_users"`. In a teammate's dev schema it might be `"dojo"."dbt_alex"."stg_ad_users"`, and the same code works for both.
2. **It records a dependency**: `department_headcount` needs `stg_ad_users`.

All those dependencies form the **DAG** (directed acyclic graph). dbt builds it in order:

```
department_map (seed) ─┐
raw_ad_users (source) ─┴─> stg_ad_users ──> department_headcount
```

If you hard-code `dbo.stg_ad_users`, dbt can't see the arrow. It might build your model first, against a table that doesn't exist yet, or one that's stale.

## Compile vs run

- **Compile** = render the Jinja and produce SQL. Nothing touches the database (mostly).
- **Run** = compile, then execute the `CREATE ... AS` in the database.

In a real project, the compiled SQL lands in `target/compiled/`. Reading it is the #1 debugging trick.
