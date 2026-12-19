---
title: What dbt is (and isn't)
minutes: 3
quiz:
  - q: What do you write in a dbt model?
    choices: ["A CREATE TABLE statement", "A SELECT statement", "A stored procedure", "An SSIS package"]
    answer: 1
    explain: You write the SELECT. dbt writes the CREATE VIEW / CREATE TABLE around it.
  - q: Where does dbt run your SQL?
    choices: ["On its own server", "Inside your database (SQL Server here)", "In Python, row by row", "In the cloud only"]
    answer: 1
    explain: dbt sends SQL to your warehouse. The data never leaves the database; dbt is just the conductor.
  - q: Which part of ELT does dbt do?
    choices: ["Extract", "Load", "Transform", "All three"]
    answer: 2
    explain: Something else lands the raw data (your bronze tables). dbt transforms it into clean tables people use.
  - q: "What does dbt do with {{ ref('stg_users') }} before sending the SQL?"
    choices: ["Sends it as is", "Replaces it with the real table name, like \"dojo\".\"dbo\".\"stg_users\"", "Runs a stored procedure", "Copies the data into memory"]
    answer: 1
    explain: dbt compiles Jinja first. The database only ever sees plain SQL.
---
You already know how to turn raw tables into clean ones in SQL Server: views, stored procedures, an SSIS package or an Agent job that runs them in the right order. **dbt** (data build tool) does the same job with less glue.

## The deal

- You write **one SELECT per file**. Each file is a **model**.
- dbt **wraps it** in `CREATE VIEW` or `CREATE TABLE` for you.
- Models refer to each other with **`{{ ref('model_name') }}`**. From those refs dbt works out the **order** to build things (the *DAG*).
- **Tests** (unique, not null, your own SQL) run after each step.
- **Docs and a lineage graph** come for free from the same files.

## What it isn't

- Not a database: your SQL runs **in SQL Server**.
- Not an extract/load tool: something else lands the raw data (your *bronze* tables). dbt is the **T in ELT**.
- Not magic: every model compiles to plain SQL you can read. In this app, tap **Compile** any time to see it.

## Why bother?

| Without dbt | With dbt |
|---|---|
| Stored procs with `DROP`/`CREATE` boilerplate | Just the SELECT |
| You maintain the run order | Worked out from `ref()` |
| Tests are ad-hoc queries | Declared next to the model, run every build |
| Docs drift | Generated from the code |
| Copy-pasted SQL | Macros (functions that write SQL) |

## How it runs

```
dbt build
```

reads your project, compiles every model's Jinja into SQL, and runs them in dependency order against the database in your **profile** (connection settings). Seeds load, models build, tests run.

This app simulates that whole loop in your browser, against fake Active Directory data, in **SQL Server's dialect**.
