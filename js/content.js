// Loads the course from content/: course.yml, lessons/*.md (YAML front matter + Markdown),
// exercises/*.yml, flashcards.yml, cheatsheet.md, library/ (the base dbt project).
import { yamlLoad } from "../vendor/vendor.js";

const BASE = new URL("../content/", import.meta.url);
const cache = new Map();

export async function text(path) {
  if (cache.has(path)) return cache.get(path);
  const p = fetch(new URL(path, BASE)).then((r) => {
    if (!r.ok) throw new Error(`Couldn't load ${path} (${r.status})`);
    return r.text();
  });
  cache.set(path, p);
  p.catch(() => cache.delete(path));
  return p;
}

function frontMatter(src) {
  const m = src.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?([\s\S]*)$/);
  return m ? [yamlLoad(m[1]) || {}, m[2]] : [{}, src];
}

export let course = null;

export async function loadCourse() {
  if (course) return course;
  const c = yamlLoad(await text("course.yml"));
  const [lessons, exercises, cards, cheatsheet] = await Promise.all([
    Promise.all(c.lessons.map(async (id) => {
      const [meta, body] = frontMatter(await text(`lessons/${id}.md`));
      return { id, ...meta, body };
    })),
    Promise.all(c.exercises.map(async (id) => ({ id, ...yamlLoad(await text(`exercises/${id}.yml`)) }))),
    text("flashcards.yml").then(yamlLoad),
    text("cheatsheet.md"),
  ]);
  lessons.forEach((l, i) => (l.n = i + 1));
  exercises.forEach((e, i) => (e.n = i + 1));
  course = { ...c, lessons, exercises, cards, cheatsheet };
  return course;
}

export const lessonById = (id) => course.lessons.find((l) => l.id === id);
export const exerciseById = (id) => course.exercises.find((e) => e.id === id);

export async function bronzeTables() {
  return Promise.all(course.bronze.map(async (t) => ({ name: t.name, types: t.types || {}, csv: await text(t.file) })));
}

export const library = (path) => text(`library/${path}`);

/** The complete dbt project for an exercise, with `code` in the file being edited. */
export async function exerciseFiles(ex, code) {
  const files = {};
  for (const p of course.core) files[p] = await library(p);
  for (const p of ex.include || []) files[p] = await library(p);
  Object.assign(files, ex.files || {});
  files[ex.edit] = code;
  return files;
}

export async function solutionOf(ex) {
  return ex.solution_from_library ? library(ex.solution_from_library) : ex.solution;
}

/** Files shown read-only next to the one being edited (everything but the core). */
export async function providedFiles(ex) {
  const out = {};
  for (const p of ex.include || []) out[p] = await library(p);
  Object.assign(out, ex.files || {});
  for (const p of course.core) out[p] = await library(p);
  return out;
}

export async function scratchStarter() {
  const files = {};
  for (const p of course.core) files[p] = await library(p);
  for (const p of ["models/staging/stg_ad_users.sql", "models/staging/stg_ad_group_members.sql"]) files[p] = await library(p);
  files["models/marts/department_headcount.sql"] =
`{{ config(materialized='table') }}

select
    department,
    count(*)                                        as user_count,
    sum(case when is_enabled = 1 then 1 else 0 end) as enabled_count
from {{ ref('stg_ad_users') }}
group by department
`;
  files["models/staging/_staging.yml"] =
`version: 2

models:
  - name: stg_ad_users
    description: One row per AD user account, cleaned.
    columns:
      - name: user_guid
        data_tests: [unique, not_null]
      - name: account_type
        data_tests:
          - accepted_values:
              arguments:
                values: ['person', 'service']
`;
  files["macros/clean_text.sql"] =
`{# Trim a text column; empty strings become null. #}
{% macro clean_text(column_name) -%}
    nullif(trim({{ column_name }}), '')
{%- endmacro %}
`;
  files["tests/assert_enabled_people_have_department.sql"] =
`-- Enabled person accounts should have a department. Rows returned = problems.
-- severity 'warn': report them, but don't stop downstream models from building.
{{ config(severity='warn') }}

select account_name
from {{ ref('stg_ad_users') }}
where is_enabled = 1 and account_type = 'person' and department is null
`;
  return files;
}
