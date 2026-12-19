---
title: Tests
minutes: 5
exercises: [c08-generic-tests, c09-singular-test]
quiz:
  - q: When does a dbt test fail?
    choices: ["When its query returns 0 rows", "When its query returns any rows", "When it takes too long", "When the model is empty"]
    answer: 1
    explain: A test is a SELECT that finds bad rows. No rows = pass.
  - q: Which are the four built-in generic tests?
    choices: ["unique, not_null, accepted_values, relationships", "primary_key, foreign_key, check, default", "min, max, avg, count", "exists, in, like, between"]
    answer: 0
    explain: Those four come with dbt. Packages and your own {% test %} macros add more.
  - q: "In dbt build, a model's test fails. What happens to models downstream of it?"
    choices: ["They run anyway", "They're skipped", "They're deleted", "dbt retries the test"]
    answer: 1
    explain: That's the point of build. Bad data doesn't flow further. (dbt run + dbt test separately wouldn't do this.)
  - q: How do you make a test report a problem without stopping the build?
    choices: ["Delete it", "config severity: warn", "Wrap it in try/catch", "You can't"]
    answer: 1
    explain: "severity: warn reports failures as warnings."
  - q: What's a relationships test?
    choices: ["Checks every value exists in another model's column, like a foreign key", "Checks two models have the same row count", "Joins two models"]
    answer: 0
    explain: "e.g. every manager_id exists as a user_id. dbt doesn't need real FK constraints for this."
---
## Generic tests: declared in YAML

```yaml
# models/staging/_staging.yml
version: 2
models:
  - name: stg_ad_users
    columns:
      - name: user_guid
        data_tests:
          - unique
          - not_null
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
```

Older projects write `tests:` instead of `data_tests:` and put `values:` directly under the test without `arguments:`. Both still work.

Each becomes a query. `not_null` on `user_guid` compiles to roughly:

```sql
select user_guid from "dojo"."dbo"."stg_ad_users" where user_guid is null
```

**Any rows returned = fail.**

## Singular tests: your own SQL

A `.sql` file in `tests/` that returns the bad rows:

```sql
-- tests/assert_no_disabled_admins.sql
select u.account_name
from {{ ref('stg_ad_users') }} u
join {{ ref('fct_group_memberships') }} m on ...
where u.is_enabled = 0 and m.group_name = 'Domain Admins'
```

## Custom generic tests

Write once, use in YAML like the built-ins:

```sql
-- macros/test_is_lower.sql
{% test is_lower(model, column_name) %}
select * from {{ model }} where {{ column_name }} <> lower({{ column_name }})
{% endtest %}
```

## Config

```yaml
- not_null:
    config:
      severity: warn            # report, don't block
      where: "is_enabled = 1"   # test only some rows
```

## build vs run + test

`dbt build` runs each model, **then its tests**, before anything downstream. A failing (error-severity) test **skips** its children, so bad data stops where it was found.
