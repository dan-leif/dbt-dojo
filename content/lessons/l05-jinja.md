---
title: "Jinja: {{ }}, {% %} and friends"
minutes: 5
exercises: [c05-jinja-loop]
quiz:
  - q: "What's the difference between {{ }} and {% %}?"
    choices: ["None", "{{ }} outputs a value into the SQL; {% %} runs logic (if, for, set) and outputs nothing itself", "{% %} is for comments", "{{ }} is only for ref()"]
    answer: 1
    explain: "Double braces print. Brace-percent controls flow."
  - q: "How do you write a Jinja comment that won't appear in the compiled SQL?"
    choices: ["-- comment", "/* comment */", "{# comment #}", "// comment"]
    answer: 2
    explain: SQL comments survive into the compiled SQL. Jinja comments disappear.
  - q: "What does {{ 'Finance' | lower }} produce?"
    choices: ["Finance", "finance", "FINANCE", "An error"]
    answer: 1
    explain: The | applies a filter. lower, upper, trim, replace, join are common.
  - q: "In a {% for %} loop, what is loop.last?"
    choices: ["The last item's value", "True on the final pass", "The loop counter", "The number of items"]
    answer: 1
    explain: "Classic use: {{ ',' if not loop.last }} to avoid a trailing comma."
  - q: "What does the - in {%- ... -%} do?"
    choices: ["Subtracts", "Strips whitespace and newlines on that side", "Negates the condition", "Comments it out"]
    answer: 1
    explain: Whitespace control. It only makes the compiled SQL tidier; the result is the same.
---
dbt models are **Jinja templates** that produce SQL. Jinja runs first, then the SQL goes to the database.

## The three kinds of braces

```sql
{# a Jinja comment: gone after compiling #}
{% set min_days = 90 %}                  -- logic: no output
select * from {{ ref('stg_ad_users') }}  -- expression: prints a value
where days_inactive > {{ min_days }}
```

## Variables and lists

```sql
{% set departments = ['Finance', 'HR', 'IT'] %}
{% set threshold = 90 %}
```

## if

```sql
select *
from {{ ref('stg_ad_users') }}
{% if target.name == 'dev' %}
where created_at > '2025-01-01'   -- smaller data while developing
{% endif %}
```

## for: let Jinja type the repetitive SQL

```sql
select
    office,
    {% for d in departments %}
    sum(case when department = '{{ d }}' then 1 else 0 end) as {{ d | lower }}_users
    {{- ',' if not loop.last }}
    {% endfor %}
from {{ ref('stg_ad_users') }}
group by office
```

Inside a loop: `loop.index` (1, 2, 3...), `loop.first`, `loop.last`.

## Filters

`{{ name | lower }}`, `| upper`, `| trim`, `| replace('a', 'b')`, `| join(', ')`, `| length`.

## Whitespace

Jinja leaves blank lines where `{% %}` tags were. Add `-` to trim: `{%- if ... -%}`, `{{- value }}`. The SQL means the same either way; trimming only makes the compiled SQL easier to read.

## Things dbt adds to Jinja

`ref()`, `source()`, `config()`, `var()`, `this`, `target`, `is_incremental()`, `env_var()`, `run_query()`, `log()`, `adapter`. You'll meet them all in this course.

## Debug habit

When something looks wrong: **Compile** and read the SQL. Ninety percent of Jinja bugs are obvious once you see what it actually produced: a missing comma, a missing quote around a string, an extra `and`.
