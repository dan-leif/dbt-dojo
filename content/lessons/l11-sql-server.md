---
title: dbt on SQL Server
minutes: 5
quiz:
  - q: Which adapter connects dbt to SQL Server?
    choices: ["dbt-postgres", "dbt-sqlserver", "dbt-mssql-native", "dbt-odbc"]
    answer: 1
    explain: "pip install dbt-sqlserver. It talks to SQL Server through Microsoft's ODBC driver."
  - q: Why can't a dbt model on SQL Server end with ORDER BY (without TOP)?
    choices: ["dbt forbids it", "dbt-sqlserver wraps models in views, and SQL Server doesn't allow ORDER BY in a view without TOP/OFFSET", "It's slower", "It can, no problem"]
    answer: 1
    explain: Even table models go through a temporary view. Sort when you query the model.
  - q: SQL Server has no boolean column type. What do dbt projects usually use?
    choices: ["varchar 'true'/'false'", "bit (1/0), compared with = 1", "int", "char(1)"]
    answer: 1
    explain: "bit columns, and WHERE is_enabled = 1 (not WHERE is_enabled)."
  - q: How do you limit rows in T-SQL?
    choices: ["LIMIT 10", "TOP (10)", "FETCH 10", "ROWNUM <= 10"]
    answer: 1
    explain: "SELECT TOP (10) ..., or ORDER BY ... OFFSET 0 ROWS FETCH NEXT 10 ROWS ONLY."
---
## Setup (on your computer, not the phone)

```
pip install dbt-sqlserver
```

`profiles.yml`:

```yaml
dojo:
  target: dev
  outputs:
    dev:
      type: sqlserver
      driver: "ODBC Driver 18 for SQL Server"
      server: "(localdb)\\MSSQLLocalDB"
      database: dojo
      schema: dbo
      windows_login: true
      encrypt: false
      trust_cert: true
```

Your **dbt-demo** repo has a working version of this for LocalDB.

## T-SQL habits that matter in dbt

| Rule | Why |
|---|---|
| No `ORDER BY` in a model (unless `TOP`) | models go through views |
| Name every column (`count(*) as n`) | views need column names |
| No duplicate column names | same |
| `bit` and `= 1`, not `true` | no boolean type |
| `TOP (n)` not `LIMIT` | T-SQL |
| `+` or `CONCAT()` for strings | `\|\|` only in SQL Server 2025 / Azure SQL |
| `datetime2`, not `timestamp` | in SQL Server, `timestamp` is a row-version type |
| Plain `WITH` for recursive CTEs | no `RECURSIVE` keyword |

## Collation

Most SQL Server databases are **case-insensitive** (`..._CI_AS`): `'Finance' = 'FINANCE'` is true, and `GROUP BY` merges the two. This app does the same. Other databases (Postgres, Snowflake) are case-*sensitive*, so dbt_utils macros and online examples sometimes assume that.

## How this app fakes SQL Server

You write T-SQL; the app checks it against the rules above, then translates it with **sqlglot** so **DuckDB** can run it in your browser. Nearly everything common works: `TOP`, `ISNULL`, `IIF`, `DATEADD`, `DATEDIFF`, `CONVERT`, `CROSS APPLY`, string `+`, integer division. Exotic T-SQL might not translate. When you're back at your computer, run the real thing in your dbt-demo repo with `dbt build --target sqlserver`.
