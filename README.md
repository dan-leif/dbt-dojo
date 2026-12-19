# dbt Dojo

Learn **dbt** on your phone. Two tracks:

- **Concepts**: 12 short lessons with quizzes, plus 44 flashcards on a spaced-repetition schedule.
- **Coding**: 12 exercises where you write real dbt (Jinja + **SQL Server** T-SQL) against fake
  Active Directory data. The app compiles, runs and checks your code right in the browser.

Plus a **scratch project** with a dbt-style terminal (`dbt build -s +model`, `dbt test`, `--vars`,
`--full-refresh`, ...), a lineage graph, a query window, and a cheat sheet.

It's a web app you install on Android from the browser (**Add to Home screen**). After the first
load it works **offline**.

**Open it:** https://dan-leif.github.io/dbt-dojo/ (once GitHub Pages is turned on for this repo)

## How the coding part works

There's no server. Everything runs on the phone:

```
your model (Jinja + T-SQL)
   │  Jinja, with a dbt-like context: ref, source, config, var, this, is_incremental,
   │  adapter.dispatch, run_query, dbt_utils.*, {% test %} blocks ...
   ▼
compiled T-SQL ── checked for things SQL Server rejects (LIMIT, ORDER BY in a view,
   │               unnamed columns, true/false, ...)
   ▼  sqlglot: T-SQL → DuckDB, plus fixes for string +, integer division, BIT, APPLY,
   │           case-insensitive comparison (like SQL Server's usual collation)
   ▼
DuckDB runs it, materialized as dbt would (view, table, incremental, ephemeral)
```

The engine is [`engine/dojo_engine.py`](engine/dojo_engine.py), running in
[Pyodide](https://pyodide.org) (Python in WebAssembly) inside a web worker. Pyodide, DuckDB,
Jinja and PyYAML come from the jsDelivr CDN on first use (about 22 MB) and are cached for offline
use; sqlglot is vendored in `vendor/`.

**It's a simulator, not dbt.** It teaches the dbt workflow and the SQL Server habits that matter.
Exotic T-SQL may not translate, and snapshots are taught but not run. Try what you learn in a
real project ([dbt-demo](https://github.com/dan-leif/dbt-demo) runs the same AD data on
SQL Server LocalDB).

## Layout

| Path | What |
|---|---|
| `index.html`, `css/`, `js/` | the app (plain ES modules, no build step) |
| `js/engine-worker.js` | loads Pyodide + the engine in a module worker, caches downloads |
| `engine/dojo_engine.py` | the dbt simulator |
| `content/course.yml` | which lessons/exercises appear, in what order; bronze table types |
| `content/lessons/*.md` | lessons: YAML front matter (title, quiz) + Markdown |
| `content/exercises/*.yml` | exercises: brief, starter, solution, hints, checks |
| `content/library/` | the base dbt project exercises start from |
| `content/data/` | the fake AD extract (from dbt-demo) |
| `content/flashcards.yml`, `content/cheatsheet.md` | cards and cheat sheet |
| `vendor/vendor.js` | CodeMirror, marked, js-yaml, bundled (rebuild: `cd tools && npm install && npm run vendor`) |
| `sw.js`, `manifest.webmanifest`, `icons/` | installable, offline |
| `tests/test_engine.py` | engine tests; checks every exercise's solution passes and starter fails |

## Adding an exercise

1. Write `content/exercises/c13-something.yml` (copy one that's close). The checker builds your
   project, builds it again with `solution`, and compares the `compare.model` results; `checks`
   adds rules like `uses: "ref('x')"`, `materialized: table`, `test_passes: name`,
   `compiled_contains: ...`, `incremental_run: true`. `steps` lets you script runs, e.g. build,
   change bronze data, build again.
2. List it in `content/course.yml`.
3. Run the tests: `pip install duckdb==1.5.1 sqlglot==30.41.0 jinja2 pyyaml pytz pytest && python -m pytest tests`.

## Releasing a change

Bump `VERSION` in `sw.js` and `APP_VERSION` in `js/engine.js` (same value) so installed apps pick
up the new files. Run locally with any static server, e.g. `python3 -m http.server`.

Progress is stored only in the browser (localStorage). **More → Back up** exports it as JSON.

Not affiliated with dbt Labs.
