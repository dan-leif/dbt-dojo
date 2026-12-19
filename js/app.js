import { loadCourse, course, lessonById, exerciseById, exerciseFiles, solutionOf, providedFiles, scratchStarter } from "./content.js";
import { engine, startEngine, onEngine, engineState, APP_VERSION } from "./engine.js";
import * as S from "./store.js";
import { el, md, resultTable, toast, errorBox, beltFor, beltIcon, download } from "./ui.js";
import { createEditor, codeBlock, snippetBar } from "./editor.js";
import { drawDag } from "./dag.js";

const $view = document.getElementById("view");
const $nav = document.getElementById("nav");
const $engine = document.getElementById("engine-pill");
const $belt = document.getElementById("belt");
let cleanup = [];
let installPrompt = null;

// ------------------------------------------------------------------ shell

function points() {
  const l = course.lessons.filter((x) => S.lesson(x.id).done).length;
  const e = course.exercises.filter((x) => S.exercise(x.id).passed).length;
  return { lessons: l, exercises: e, total: l + e };
}

function refreshBelt() {
  const b = beltFor(points().total);
  $belt.replaceChildren(beltIcon(b.color), el("span.belt-name", b.name));
  $belt.title = `${b.points} points` + (b.next ? ` · ${b.next.at - b.points} to ${b.next.name}` : "");
}

onEngine((st) => {
  $engine.dataset.status = st.status;
  $engine.textContent = st.status === "ready" ? "Engine ready" : st.status === "loading" ? `Loading ${Math.max(1, st.pct | 0)}%`
    : st.status === "error" ? "Engine error" : "Engine off";
  $engine.title = st.text;
  if (st.status === "ready") S.setting("autoStart", true);
});
$engine.addEventListener("click", () => (location.hash = "#/about"));

window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installPrompt = e; });

document.addEventListener("focusin", (e) => {
  if (e.target.closest(".cm-editor, textarea, input")) document.body.classList.add("typing");
});
document.addEventListener("focusout", () => setTimeout(() => {
  if (!document.activeElement?.closest(".cm-editor, textarea, input")) document.body.classList.remove("typing");
}, 50));

const ROUTES = [
  [/^#?\/?$/, renderHome, "home"],
  [/^#\/learn$/, renderLearn, "learn"],
  [/^#\/learn\/([\w-]+)$/, (m) => renderLesson(m[1]), "learn"],
  [/^#\/code$/, renderCode, "code"],
  [/^#\/code\/([\w-]+)$/, (m) => renderExercise(m[1]), "code"],
  [/^#\/cards$/, renderCards, "cards"],
  [/^#\/scratch$/, renderScratch, "scratch"],
  [/^#\/cheats$/, renderCheats, "more"],
  [/^#\/about$/, renderAbout, "more"],
];

async function route() {
  cleanup.forEach((f) => { try { f(); } catch {} });
  cleanup = [];
  document.body.classList.remove("typing");
  const h = location.hash || "#/";
  for (const [re, fn, tab] of ROUTES) {
    const m = h.match(re);
    if (m) {
      $nav.querySelectorAll("a").forEach((a) => a.classList.toggle("active", a.dataset.tab === tab));
      $view.replaceChildren(el("div.loading", "Loading…"));
      try {
        const node = await fn(m);
        $view.replaceChildren(node);
      } catch (e) {
        console.error(e);
        $view.replaceChildren(el("div.page", el("h2", "Something went wrong"), el("pre", String(e.stack || e))));
      }
      window.scrollTo(0, 0);
      refreshBelt();
      return;
    }
  }
  location.hash = "#/";
}

// ------------------------------------------------------------------ home

function renderHome() {
  const p = points();
  const b = beltFor(p.total);
  const nextLesson = course.lessons.find((l) => !S.lesson(l.id).done);
  const nextEx = course.exercises.find((x) => !S.exercise(x.id).passed);
  const due = dueCards().length;
  const pct = b.next ? Math.round(((p.total - b.at) / (b.next.at - b.at)) * 100) : 100;
  const standalone = matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  return el("div.page",
    el("section.hero",
      el("div.hero-belt", beltIcon(b.color, 54)),
      el("div",
        el("h1", b.name),
        el("div.muted", `${p.lessons}/${course.lessons.length} lessons · ${p.exercises}/${course.exercises.length} exercises`),
        el("div.progress", el("div", { style: { width: pct + "%" } })),
        el("div.muted.small", b.next ? `${b.next.at - p.total} more to ${b.next.name}` : "You've done it all. Time for the real thing."))),
    el("div.tiles",
      tile("📖", "Concepts", nextLesson ? `Next: ${nextLesson.title}` : "All lessons done", nextLesson ? `#/learn/${nextLesson.id}` : "#/learn"),
      tile("⌨️", "Coding", nextEx ? `Next: ${nextEx.title}` : "All exercises passed", nextEx ? `#/code/${nextEx.id}` : "#/code"),
      tile("🃏", "Flashcards", due ? `${due} to review` : "Nothing due. Come back tomorrow", "#/cards"),
      tile("🧪", "Scratch project", "A dbt project to play with, with a terminal", "#/scratch")),
    !standalone ? el("section.card.install",
      el("h3", "Install on your phone"),
      el("p", "Open your browser menu and choose ", el("b", "Add to Home screen"), " (or ", el("b", "Install app"),
        "). It then opens full screen and works offline."),
      installPrompt ? el("button.btn.primary", { onclick: async () => { installPrompt.prompt(); installPrompt = null; } }, "Install now") : null) : null,
    el("section.card",
      el("h3", "How this works"),
      el("p", "Two tracks. ", el("b", "Concepts"), ": short lessons with quizzes, and flashcards to make them stick. ",
        el("b", "Coding"), ": write real dbt (Jinja + SQL Server SQL) against fake Active Directory data. The app compiles, runs and checks it right on your phone."),
      el("p.muted.small", "The coding engine is Python running in your browser (about 22 MB to download once, then it works offline).")));
}

function tile(icon, title, sub, href) {
  return el("a.tile", { href }, el("div.tile-icon", icon), el("div", el("div.tile-title", title), el("div.muted.small", sub)));
}

// ------------------------------------------------------------------ learn

function renderLearn() {
  return el("div.page",
    el("h1", "Concepts"),
    el("p.muted", "Short lessons, each with a quiz. Score 75% or more to count it."),
    el("ol.list", course.lessons.map((l) => {
      const st = S.lesson(l.id);
      return el("li", el("a.row", { href: `#/learn/${l.id}` },
        el("span.badge" + (st.done ? ".done" : ""), st.done ? "✓" : l.n),
        el("span.row-main", el("span.row-title", l.title), el("span.muted.small", `${l.minutes || 3} min` + (st.total ? ` · quiz ${st.score}/${st.total}` : ""))),
        el("span.chev", "›")));
    })));
}

function renderLesson(id) {
  const l = lessonById(id);
  if (!l) return el("div.page", "No such lesson.");
  const idx = course.lessons.indexOf(l);
  const next = course.lessons[idx + 1];
  const practice = (l.exercises || []).map(exerciseById).filter(Boolean);
  return el("div.page.lesson",
    el("a.back", { href: "#/learn" }, "‹ Concepts"),
    el("div.muted.small", `Lesson ${l.n} of ${course.lessons.length} · ${l.minutes || 3} min`),
    el("h1", l.title),
    md(l.body),
    practice.length ? el("section.card.practice", el("h3", "Practice"),
      practice.map((x) => el("a.row", { href: `#/code/${x.id}` },
        el("span.badge" + (S.exercise(x.id).passed ? ".done" : ""), S.exercise(x.id).passed ? "✓" : "⌨"),
        el("span.row-main", el("span.row-title", x.title), el("span.muted.small", x.summary || "")), el("span.chev", "›")))) : null,
    l.quiz?.length ? quiz(l) : null,
    el("div.nav-row",
      idx > 0 ? el("a.btn", { href: `#/learn/${course.lessons[idx - 1].id}` }, "‹ Previous") : el("span"),
      next ? el("a.btn", { href: `#/learn/${next.id}` }, "Next ›") : el("a.btn", { href: "#/code" }, "On to coding ›")));
}

function quiz(l) {
  const box = el("section.card.quiz");
  let i = 0, score = 0;
  const order = l.quiz.map((q, k) => k);
  const show = () => {
    if (i >= l.quiz.length) {
      const st = S.lesson(l.id);
      const pass = score / l.quiz.length >= 0.75;
      st.score = Math.max(st.score || 0, score);
      st.total = l.quiz.length;
      if (pass) st.done = true;
      S.save();
      refreshBelt();
      box.replaceChildren(
        el("h3", pass ? "Lesson complete 🎉" : "Almost"),
        el("p", `You got ${score} of ${l.quiz.length}.` + (pass ? "" : " Get 75% to count this lesson. Reread and try again.")),
        el("button.btn", { onclick: () => { i = 0; score = 0; show(); } }, "Retake quiz"));
      return;
    }
    const q = l.quiz[order[i]];
    let answered = false;
    const feedback = el("div.feedback");
    const choices = q.choices.map((c, k) => el("button.choice", {
      type: "button",
      onclick: (ev) => {
        if (answered) return;
        answered = true;
        const right = k === q.answer;
        if (right) score++;
        ev.currentTarget.classList.add(right ? "right" : "wrong");
        choices[q.answer].classList.add("right");
        feedback.replaceChildren(el("div." + (right ? "ok" : "bad"), right ? "Correct." : "Not quite."), q.explain ? md(q.explain) : null,
          el("button.btn.primary", { onclick: () => { i++; show(); } }, i + 1 < l.quiz.length ? "Next question" : "See score"));
      },
    }, c));
    box.replaceChildren(el("div.muted.small", `Quiz · question ${i + 1} of ${l.quiz.length}`), el("h3", q.q), el("div.choices", choices), feedback);
  };
  show();
  return box;
}

// ------------------------------------------------------------------ code list

function renderCode() {
  return el("div.page",
    el("h1", "Coding"),
    el("p.muted", "Write dbt models in Jinja + SQL Server SQL. Each exercise builds on the fake AD data. Compile to see the SQL, Run to see rows, Check to pass."),
    el("ol.list", course.exercises.map((x) => {
      const st = S.exercise(x.id);
      return el("li", el("a.row", { href: `#/code/${x.id}` },
        el("span.badge" + (st.passed ? ".done" : st.code ? ".started" : ""), st.passed ? "✓" : x.n),
        el("span.row-main", el("span.row-title", x.title), el("span.muted.small", x.summary || "")),
        el("span.chev", "›")));
    })));
}

// ------------------------------------------------------------------ exercise

function focusPath(ex, files) {
  if (ex.edit.startsWith("models/") && ex.edit.endsWith(".sql")) return ex.edit;
  if (ex.edit.startsWith("tests/")) return ex.edit;
  const name = ex.compare?.model;
  if (name) {
    const p = Object.keys(files).find((f) => f.startsWith("models/") && f.endsWith(`/${name}.sql`));
    if (p) return p;
  }
  return null;
}

async function renderExercise(id) {
  const ex = exerciseById(id);
  if (!ex) return el("div.page", "No such exercise.");
  const st = S.exercise(id);
  startEngine().catch(() => {});
  const provided = await providedFiles(ex);
  const idx = course.exercises.indexOf(ex);
  const next = course.exercises[idx + 1];
  let current = ex.edit;
  let code = st.code ?? ex.starter;
  let hintsShown = 0;

  const status = el("span.ex-status" + (st.passed ? ".done" : ""), st.passed ? "✓ Passed" : "");
  const fileTabs = el("div.file-tabs");
  const editorHost = el("div.editor-host");
  const out = outputPanel();
  const ed = createEditor(editorHost, {
    doc: code, path: ex.edit,
    onChange: (v) => {
      if (current !== ex.edit) return;
      code = v; st.code = v; S.save();
      ed.markLine(null);
      if (out.active() === "compiled") scheduleCompile();
    },
    onRun: () => run(),
  });
  cleanup.push(() => ed.destroy());
  const bar = snippetBar(ed, () => current);

  const allTabs = [ex.edit, ...Object.keys(provided).filter((p) => p !== ex.edit)];
  const drawTabs = () => fileTabs.replaceChildren(...allTabs.map((p) => el("button.file-tab" + (p === current ? ".active" : ""), {
    type: "button", title: p,
    onclick: () => {
      current = p;
      ed.set(p === ex.edit ? code : provided[p], p);
      ed.setReadOnly(p !== ex.edit);
      bar.refresh();
      drawTabs();
    },
  }, p === ex.edit ? "✎ " : "🔒 ", p.split("/").pop())));
  drawTabs();

  const filesNow = () => exerciseFiles(ex, code);
  let compileTimer = null;
  const scheduleCompile = () => { clearTimeout(compileTimer); compileTimer = setTimeout(() => compile(false), 700); };

  async function compile(switchTab = true) {
    const files = await filesNow();
    const path = focusPath(ex, files);
    if (!path) { out.show("compiled", el("p.muted", "This exercise is a YAML file. Tap Run to run dbt build and see the tests.")); if (switchTab) out.select("compiled"); return; }
    if (engineState.status !== "ready") out.show("compiled", el("p.muted", "Starting the engine…"));
    if (switchTab) out.select("compiled");
    const r = await engine.compile(files, path);
    if (!r.ok) { out.show("compiled", errorBox(r.error, { onLine: lineJump(path) })); markIfEditing(r.error, path); return; }
    const nodes = [];
    if (path !== ex.edit) nodes.push(el("div.muted.small", `Compiled ${path.split("/").pop()}, which uses your ${ex.edit.split("/").pop()}`));
    nodes.push(lintList(r.lint));
    const box = el("div.code-out");
    nodes.push(box);
    if (r.relation) nodes.push(el("div.muted.small", `Builds ${r.config?.materialized || "view"} ${r.relation}` + (r.refs?.length ? ` · refs: ${r.refs.join(", ")}` : "") + (r.sources?.length ? ` · sources: ${r.sources.join(", ")}` : "")));
    out.show("compiled", ...nodes);
    cleanup.push(codeBlock(box, r.sql.trim() || "-- (empty)").destroy);
    if (r.ddl) {
      const dbox = el("div.code-out");
      out.show("ddl", dbox);
      cleanup.push(codeBlock(dbox, r.ddl).destroy);
    }
  }

  function lineJump(path) { return path === ex.edit ? (n) => { if (current !== ex.edit) fileTabs.firstChild.click(); ed.markLine(n); } : null; }
  function markIfEditing(err, path) { if (err?.line && (err.path === ex.edit || (!err.path && path === ex.edit))) ed.markLine(err.line); }

  async function run() {
    const files = await filesNow();
    const path = focusPath(ex, files);
    out.select("result");
    out.show("result", el("p.muted", engineState.status === "ready" ? "Running…" : "Starting the engine (first time takes a while)…"));
    if (!path) {
      const r = await engine.command(files, "dbt build", { reset: true });
      showBuild(r);
      return;
    }
    const r = await engine.preview(files, path);
    if (r.log?.length) out.show("log", el("pre.log", r.log.join("\n")));
    if (!r.ok) {
      out.show("result", errorBox(r.error, { onLine: r.error?.path === ex.edit || !r.error?.path ? lineJump(path) : null }), r.upstream ? el("p.muted.small", `Failed while building ${r.upstream}, upstream of your model.`) : null);
      markIfEditing(r.error, path);
      if (r.sql) showCompiled(r);
      return;
    }
    if (r.kind === "test") {
      out.show("result", el("div." + (r.failures ? "bad" : "ok"), r.failures ? `Test fails: ${r.failures} row(s) returned` : "Test passes: no rows returned"),
        resultTable(r.columns, r.rows, r.failures));
    } else {
      out.show("result", lintList(r.lint), resultTable(r.columns, r.rows, r.total));
    }
    showCompiled(r);
  }

  function showCompiled(r) {
    const box = el("div.code-out");
    out.show("compiled", lintList(r.lint), box);
    cleanup.push(codeBlock(box, (r.sql || "").trim()).destroy);
    if (r.ddl) { const d = el("div.code-out"); out.show("ddl", d); cleanup.push(codeBlock(d, r.ddl).destroy); }
  }

  function showBuild(r) {
    out.show("log", el("pre.log", (r.log || [r.error?.message]).join("\n")));
    const res = r.results || [];
    out.show("result", !r.ok && r.error ? errorBox(r.error) : null, buildSummary(res));
  }

  async function check() {
    const files = await filesNow();
    out.select("check");
    out.show("check", el("p.muted", engineState.status === "ready" ? "Checking…" : "Starting the engine…"));
    const spec = { files, solution_files: await exerciseFiles(ex, await solutionOf(ex)), edit: ex.edit,
                   compare: ex.compare, checks: ex.checks, steps: ex.steps, vars: ex.vars };
    const r = await engine.check(spec);
    if (r.log?.length) out.show("log", el("pre.log", r.log.join("\n")));
    if (r.error && !r.items) { out.show("check", errorBox(r.error)); return; }
    const items = (r.items || []).map((i) => el("li." + (i.ok ? "ok" : "bad"), el("span.mark", i.ok ? "✓" : "✗"),
      el("span", i.text, i.hint ? el("div.muted.small", "💡 " + i.hint) : null, i.diff ? diffView(i.diff) : null)));
    if (r.error?.line) markIfEditing(r.error, ex.edit);
    const nodes = [el("ul.checks", items)];
    if (r.passed) {
      const first = !st.passed;
      st.passed = true; S.save(); refreshBelt();
      status.textContent = "✓ Passed"; status.classList.add("done");
      nodes.unshift(el("div.pass-banner", "Passed! 🥋", first ? el("div.small", "+1 point") : null));
      if (next) nodes.push(el("a.btn.primary", { href: `#/code/${next.id}` }, `Next: ${next.title} ›`));
      if (first) toast("Exercise passed!", "ok");
    }
    if (r.preview) nodes.push(el("h4", "Your result"), resultTable(r.preview.columns, r.preview.rows, r.preview.total));
    out.show("check", ...nodes);
  }

  const hintBox = el("div.hints");
  const showHint = () => {
    if (!ex.hints?.length) return toast("No hints for this one");
    if (hintsShown >= ex.hints.length) return toast("That's all the hints. Try Solution.");
    hintBox.append(el("div.hint", el("b", `Hint ${hintsShown + 1}: `), ex.hints[hintsShown]));
    hintsShown++;
  };
  const showSolution = async () => {
    if (!confirm("Show the solution? Trying first teaches more, but it's your call.")) return;
    const sol = await solutionOf(ex);
    const box = el("div.code-out");
    hintBox.append(el("div.solution", el("div.row-title", "Solution"), box,
      el("button.btn", { onclick: () => { if (current !== ex.edit) fileTabs.firstChild.click(); ed.set(sol); toast("Solution pasted into the editor"); } }, "Use it")));
    cleanup.push(codeBlock(box, sol, ex.edit).destroy);
  };
  const reset = () => {
    if (!confirm("Reset your code to the starter?")) return;
    if (current !== ex.edit) fileTabs.firstChild.click();
    ed.set(ex.starter);
  };

  const brief = el("details.brief", { open: !st.code ? true : null },
    el("summary", "The task"), md(ex.brief),
    ex.lesson ? el("a.small", { href: `#/learn/${ex.lesson}` }, `Lesson: ${lessonById(ex.lesson)?.title || ex.lesson} ›`) : null);

  return el("div.page.exercise",
    el("div.ex-head", el("a.back", { href: "#/code" }, "‹ Coding"), status),
    el("h1", `${ex.n}. ${ex.title}`),
    brief,
    fileTabs,
    editorHost,
    bar,
    el("div.actions",
      el("button.btn", { type: "button", onclick: () => compile() }, "Compile"),
      el("button.btn", { type: "button", onclick: () => run() }, "▶ Run"),
      el("button.btn.primary", { type: "button", onclick: () => check() }, "✓ Check"),
      el("details.more-menu", el("summary.btn", "⋯"),
        el("div.menu",
          el("button", { type: "button", onclick: showHint }, "Hint"),
          el("button", { type: "button", onclick: showSolution }, "Solution"),
          el("button", { type: "button", onclick: reset }, "Reset to starter")))),
    hintBox,
    out.node,
    el("div.nav-row",
      idx > 0 ? el("a.btn", { href: `#/code/${course.exercises[idx - 1].id}` }, "‹ Previous") : el("span"),
      next ? el("a.btn", { href: `#/code/${next.id}` }, "Next ›") : el("span")));
}

function lintList(lint) {
  const items = lint || [];
  if (!items.length) return null;
  return el("div.lint", items.map((w) => el("div" + (w.level === "error" ? ".err" : ""),
    w.level === "error" ? "⛔ SQL Server would reject this: " : "⚠️ ", w.message, w.line ? ` (line ${w.line})` : "",
    w.hint ? el("div.muted.small", w.hint) : null)));
}

function diffView(d) {
  const rows = (title, list) => list?.length ? el("div", el("div.small.muted", title), resultTable(d.columns, list)) : null;
  return el("div.diff", rows("Expected but not in yours (sample):", d.expected_not_found), rows("In yours but not expected (sample):", d.unexpected));
}

function buildSummary(results) {
  if (!results.length) return el("p.muted", "Nothing ran.");
  return el("ul.build", results.map((r) => {
    const icon = { success: "✓", pass: "✓", fail: "✗", error: "✗", skipped: "⤼", warn: "⚠" }[r.status] || "•";
    const what = r.kind === "test" ? (r.status === "fail" ? `test failed (${r.failures} rows)` : r.status === "pass" ? "test passed" : r.status)
      : r.kind === "seed" ? `seed, ${r.rows} rows` : `${r.materialized}${r.rows != null ? `, ${r.rows} rows` : ""}`;
    return el("li." + r.status, el("span.mark", icon), el("span", el("b", r.name), " ", el("span.muted.small", what),
      r.error ? el("div.small.err", r.error.message) : null, r.message ? el("div.small.muted", r.message) : null));
  }));
}

function outputPanel(tabs = [["result", "Result"], ["compiled", "Compiled"], ["ddl", "DDL"], ["log", "Log"], ["check", "Check"]]) {
  const bodies = {};
  const btns = {};
  let active = tabs[0][0];
  const head = el("div.out-tabs");
  const wrap = el("div.out-body");
  for (const [k, label] of tabs) {
    bodies[k] = el("div.out-pane", { "data-k": k }, el("p.muted.small", placeholderFor(k)));
    btns[k] = el("button.out-tab", { type: "button", onclick: () => select(k) }, label);
    head.append(btns[k]);
    wrap.append(bodies[k]);
  }
  function select(k) {
    active = k;
    for (const [x] of tabs) { bodies[x].hidden = x !== k; btns[x].classList.toggle("active", x === k); }
  }
  select(active);
  return {
    node: el("section.output", head, wrap),
    show(k, ...nodes) { bodies[k].replaceChildren(...nodes.filter(Boolean)); btns[k].classList.add("has"); },
    select, active: () => active, body: (k) => bodies[k],
  };
}

function placeholderFor(k) {
  return ({ result: "Tap ▶ Run to build your model and see its rows.", compiled: "Tap Compile to see the SQL dbt sends to SQL Server.",
            ddl: "What dbt wraps around your SELECT appears here after Compile or Run.", log: "dbt's log appears here.",
            check: "Tap ✓ Check when you think you're done.", terminal: "Type a dbt command or tap one above.",
            graph: "", query: "" })[k] || "";
}

// ------------------------------------------------------------------ cards

const INTERVALS = [0, 1, 3, 7, 16, 35];
const today = () => new Date().toISOString().slice(0, 10);
const addDays = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10); };

function dueCards() {
  const t = today();
  const due = course.cards.filter((c) => { const s = S.card(c.id); return s.seen && s.due <= t; });
  const newToday = Object.values(S.store.cards || {}).filter((s) => s.firstSeen === t).length;
  const fresh = course.cards.filter((c) => !S.card(c.id).seen).slice(0, Math.max(0, 10 - newToday));
  return [...due, ...fresh];
}

function renderCards() {
  const page = el("div.page.cards");
  let queue = dueCards();
  let flipped = false;
  const learned = () => course.cards.filter((c) => S.card(c.id).box >= 3).length;
  const draw = () => {
    if (!queue.length) {
      page.replaceChildren(el("h1", "Flashcards"), el("section.card",
        el("h3", "All done for today 🎉"),
        el("p", `${learned()} of ${course.cards.length} cards are well learned. New cards come 10 a day; reviews come back on a schedule (1, 3, 7, 16, 35 days).`),
        el("button.btn", { onclick: () => { queue = [...course.cards].sort(() => Math.random() - 0.5).slice(0, 10); draw(); } }, "Practice 10 random cards anyway")));
      return;
    }
    const c = queue[0];
    const s = S.card(c.id);
    const cardEl = el("button.flashcard" + (flipped ? ".flipped" : ""), { type: "button", onclick: () => { flipped = !flipped; draw(); } },
      el("div.fc-face", flipped ? [el("div.fc-q.muted.small", c.front), el("div.fc-back", c.back)] : el("div.fc-front", c.front)),
      el("div.muted.small", flipped ? "" : "Tap to flip"));
    const grade = (good) => {
      if (!s.seen) s.firstSeen = today();
      s.seen = (s.seen || 0) + 1;
      s.box = good ? Math.min(5, (s.box || 0) + 1) : 0;
      s.due = addDays(INTERVALS[s.box]);
      S.save();
      queue.shift();
      if (!good) queue.splice(Math.min(3, queue.length), 0, c);
      flipped = false;
      draw();
    };
    page.replaceChildren(el("h1", "Flashcards"),
      el("div.muted.small", `${queue.length} left today · ${s.seen ? "review" : "new card"}`),
      cardEl,
      flipped ? el("div.grade", el("button.btn.bad", { onclick: () => grade(false) }, "Again"), el("button.btn.primary", { onclick: () => grade(true) }, "Got it")) : null);
  };
  draw();
  return page;
}

// ------------------------------------------------------------------ scratch

async function renderScratch() {
  startEngine().catch(() => {});
  let sc = S.store.scratch;
  if (!sc?.files) { sc = { files: await scratchStarter(), open: "models/marts/department_headcount.sql" }; S.setScratch(sc); }
  let current = sc.files[sc.open] != null ? sc.open : Object.keys(sc.files)[0];
  const editorHost = el("div.editor-host");
  const out = outputPanel([["terminal", "Terminal"], ["result", "Result"], ["compiled", "Compiled"], ["graph", "Graph"], ["query", "Query"]]);
  const ed = createEditor(editorHost, {
    doc: sc.files[current], path: current,
    onChange: (v) => { sc.files[current] = v; S.setScratch(sc); ed.markLine(null); },
    onRun: () => runFile(),
  });
  cleanup.push(() => ed.destroy());
  const bar = snippetBar(ed, () => current);
  const picker = el("select.file-picker", { onchange: (e) => open(e.target.value) });
  const drawPicker = () => {
    const paths = Object.keys(sc.files).sort();
    picker.replaceChildren(...paths.map((p) => el("option", { value: p, selected: p === current ? true : null }, p)));
  };
  drawPicker();
  function open(p) { current = p; sc.open = p; S.setScratch(sc); ed.set(sc.files[p], p); bar.refresh(); drawPicker(); }

  const newFile = () => {
    const p = prompt("New file path, e.g. models/marts/my_model.sql, macros/my_macro.sql, tests/assert_x.sql, models/marts/_marts.yml", "models/marts/new_model.sql");
    if (!p) return;
    const path = p.trim().replace(/^\/+/, "");
    if (!/^(models|macros|tests|seeds|snapshots)\/.+\.(sql|ya?ml|csv)$/.test(path)) return toast("Put it under models/, macros/, tests/ or seeds/, ending in .sql, .yml or .csv", "bad");
    if (sc.files[path] != null) return toast("That file exists");
    sc.files[path] = path.endsWith(".yml") ? "version: 2\n\nmodels:\n  - name: \n" : path.endsWith(".csv") ? "col_a,col_b\n" : path.startsWith("macros/") ? "{% macro my_macro() -%}\n\n{%- endmacro %}\n" : "select\n    \nfrom {{ ref('stg_ad_users') }}\n";
    S.setScratch(sc); open(path);
  };
  const renameFile = () => {
    const p = prompt("Rename to", current);
    if (!p || p === current) return;
    if (sc.files[p] != null) return toast("That file exists");
    sc.files[p] = sc.files[current]; delete sc.files[current]; S.setScratch(sc); open(p);
  };
  const deleteFile = () => {
    if (["dbt_project.yml", "models/sources.yml"].includes(current)) return toast("Keep that one: the project needs it");
    if (!confirm(`Delete ${current}?`)) return;
    delete sc.files[current]; S.setScratch(sc); open(Object.keys(sc.files).sort()[0]);
  };
  const resetProject = async () => {
    if (!confirm("Replace the scratch project with the starter files? Your changes will be lost.")) return;
    sc = { files: await scratchStarter(), open: "models/marts/department_headcount.sql" }; S.setScratch(sc); open(sc.open);
  };
  const exportZip = async () => {
    const r = await engine.zip(sc.files, "dojo_project");
    if (!r.ok) return toast("Export failed", "bad");
    const bytes = Uint8Array.from(atob(r.base64), (c) => c.charCodeAt(0));
    const file = new File([bytes], "dojo_project.zip", { type: "application/zip" });
    if (navigator.canShare && navigator.canShare({ files: [file] })) {
      try { await navigator.share({ files: [file], title: "dbt Dojo project" }); return; } catch {}
    }
    download("dojo_project.zip", file);
  };

  // terminal
  const termLog = el("pre.log.terminal-log", "");
  const input = el("input.term-input", { type: "text", value: "dbt build", autocapitalize: "off", autocomplete: "off", spellcheck: "false",
    onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); runCmd(input.value); } } });
  const history = [];
  async function runCmd(cmd, opts = {}) {
    cmd = cmd.trim(); if (!cmd) return;
    history.unshift(cmd);
    out.select("terminal");
    termLog.textContent += (termLog.textContent ? "\n" : "") + `$ ${cmd}\n` + (engineState.status === "ready" ? "" : "(starting the engine…)\n");
    termLog.scrollTop = 1e9;
    const r = await engine.command(sc.files, cmd, opts);
    termLog.textContent += (r.log || [r.error?.message || "error"]).join("\n") + "\n";
    if (r.error && !r.log) termLog.textContent += (r.error.hint ? "Hint: " + r.error.hint + "\n" : "");
    termLog.scrollTop = 1e9;
    const errs = (r.results || []).filter((x) => x.status === "error" && x.path === current && x.error?.line);
    if (errs[0]) ed.markLine(errs[0].error.line);
  }
  const chips = ["dbt build", "dbt run", "dbt test", "dbt seed", "dbt compile", "dbt ls", "dbt build --full-refresh", "dbt debug"];
  out.show("terminal",
    el("div.chips", chips.map((c) => el("button.chip", { type: "button", onclick: () => { input.value = c; runCmd(c); } }, c.replace("dbt ", ""))),
      el("button.chip", { type: "button", onclick: () => runCmd("dbt ls", { reset: true }).then(() => toast("Database reset: only the bronze tables are left")) }, "reset db"),
      el("button.chip", { type: "button", onclick: () => (termLog.textContent = "") }, "clear")),
    el("div.term-row", el("span.prompt", "$"), input, el("button.btn", { type: "button", onclick: () => runCmd(input.value) }, "Run")),
    termLog,
    el("p.muted.small", "Selectors work: dbt build -s +department_headcount · dbt test -s stg_ad_users · --vars '{stale_after_days: 30}'"));

  // query
  const qInput = el("textarea.query", { rows: 4, spellcheck: "false" }, "select top 20 account_name, department, is_enabled\nfrom dbo.stg_ad_users");
  const qOut = el("div");
  out.show("query", el("p.muted.small", "Ad-hoc T-SQL against what you've built, like a query window in SSMS. Run dbt build first."), qInput,
    el("button.btn", { type: "button", onclick: async () => {
      qOut.replaceChildren(el("p.muted", "Running…"));
      const r = await engine.query(qInput.value);
      qOut.replaceChildren(r.ok ? el("div", lintList(r.lint), resultTable(r.columns, r.rows)) : errorBox(r.error));
    } }, "Run query"), qOut);

  // graph
  const graphBox = el("div.graph-box");
  let showTests = false;
  async function drawGraph() {
    graphBox.replaceChildren(el("p.muted", "Drawing…"));
    const r = await engine.dag(sc.files);
    if (!r.ok) return graphBox.replaceChildren(errorBox(r.error));
    graphBox.replaceChildren(
      el("label.small", el("input", { type: "checkbox", checked: showTests ? true : null, onchange: (e) => { showTests = e.target.checked; drawGraph(); } }), " show tests"),
      el("div.dag-wrap", drawDag(r.nodes, { showTests, onSelect: (n) => { if (sc.files[n.path] != null) { open(n.path); window.scrollTo({ top: 0, behavior: "smooth" }); } } })),
      el("p.muted.small", "Tap a box to open its file."),
      r.errors?.length ? errorBox(r.errors[0]) : null);
  }
  out.show("graph", el("button.btn", { type: "button", onclick: drawGraph }, "Draw lineage graph"), graphBox);

  async function runFile() {
    const isYml = /\.ya?ml$/.test(current);
    if (isYml || current.startsWith("seeds/") || current === "dbt_project.yml") return runCmd("dbt build");
    if (current.startsWith("macros/")) return toast("Macros run when a model calls them. Open a model and tap Run.");
    out.select("result");
    out.show("result", el("p.muted", "Running…"));
    const r = await engine.preview(sc.files, current, { reset: false });
    if (!r.ok) {
      out.show("result", errorBox(r.error, { onLine: r.error?.path === current || !r.error?.path ? (n) => ed.markLine(n) : null }),
        r.upstream ? el("p.muted.small", `Failed while building ${r.upstream} first.`) : null);
      if (r.error?.line && (!r.error.path || r.error.path === current)) ed.markLine(r.error.line);
    } else if (r.kind === "test") {
      out.show("result", el("div." + (r.failures ? "bad" : "ok"), r.failures ? `Test fails: ${r.failures} row(s)` : "Test passes: no rows"), resultTable(r.columns, r.rows, r.failures));
    } else {
      out.show("result", lintList(r.lint), resultTable(r.columns, r.rows, r.total));
    }
    if (r.sql) { const box = el("div.code-out"); out.show("compiled", box, r.ddl ? el("details", el("summary.small", "DDL"), el("pre.small", r.ddl)) : null); cleanup.push(codeBlock(box, r.sql.trim()).destroy); }
  }

  return el("div.page.scratch",
    el("h1", "Scratch project"),
    el("p.muted.small", "A small dbt project on the AD data. Edit anything, add models, run dbt commands. Saved on this phone."),
    el("div.file-row", picker,
      el("button.icon-btn", { type: "button", title: "New file", onclick: newFile }, "＋"),
      el("details.more-menu", el("summary.icon-btn", "⋯"),
        el("div.menu",
          el("button", { type: "button", onclick: renameFile }, "Rename file"),
          el("button", { type: "button", onclick: deleteFile }, "Delete file"),
          el("button", { type: "button", onclick: exportZip }, "Export project (.zip)"),
          el("button", { type: "button", onclick: resetProject }, "Reset to starter project")))),
    editorHost,
    bar,
    el("div.actions",
      el("button.btn", { type: "button", onclick: async () => {
        out.select("compiled");
        if (!/\.sql$/.test(current) || !current.startsWith("models/") && !current.startsWith("tests/")) return out.show("compiled", el("p.muted", "Open a model or test to compile it."));
        const r = await engine.compile(sc.files, current);
        if (!r.ok) { out.show("compiled", errorBox(r.error, { onLine: (n) => ed.markLine(n) })); if (r.error.line) ed.markLine(r.error.line); return; }
        const box = el("div.code-out"); out.show("compiled", lintList(r.lint), box); cleanup.push(codeBlock(box, r.sql.trim()).destroy);
      } }, "Compile"),
      el("button.btn.primary", { type: "button", onclick: runFile }, "▶ Run file"),
      el("button.btn", { type: "button", onclick: () => runCmd("dbt build") }, "dbt build")),
    out.node);
}

// ------------------------------------------------------------------ cheats & about

function renderCheats() {
  return el("div.page.cheats", el("h1", "Cheat sheet"), el("p.muted.small", "Tap Copy on any block."), md(course.cheatsheet));
}

function renderAbout() {
  const st = engineState;
  const v = st.versions;
  const fileIn = el("input", { type: "file", accept: "application/json", hidden: true, onchange: async (e) => {
    const f = e.target.files[0]; if (!f) return;
    try { S.importAll(await f.text()); toast("Progress restored", "ok"); route(); } catch { toast("That file didn't look right", "bad"); }
  } });
  return el("div.page",
    el("h1", "More"),
    el("a.row.card", { href: "#/cheats" }, el("span.row-main", el("span.row-title", "📋 Cheat sheet"), el("span.muted.small", "Jinja, config, tests, commands, T-SQL reminders")), el("span.chev", "›")),
    el("section.card",
      el("h3", "Engine"),
      el("p", el("b", st.status === "ready" ? "Ready" : st.status === "loading" ? "Loading…" : st.status === "error" ? "Error" : "Not loaded"), " · ", st.text),
      v ? el("p.muted.small", `DuckDB ${v.duckdb} · sqlglot ${v.sqlglot} · Jinja ${v.jinja2} · in Pyodide (Python in WebAssembly)`) : null,
      st.status !== "ready" ? el("button.btn.primary", { onclick: () => { startEngine().catch(() => {}); toast("Starting the engine"); } }, "Load engine now") : null,
      el("label.row-check", el("input", { type: "checkbox", checked: S.setting("autoStart") ? true : null, onchange: (e) => S.setting("autoStart", e.target.checked) }),
        " Start the engine when the app opens")),
    el("section.card",
      el("h3", "Your progress"),
      el("p.muted.small", "Stored only in this browser. Back it up before clearing browser data or switching phones."),
      el("div.btn-row",
        el("button.btn", { onclick: () => download("dbt-dojo-progress.json", new Blob([S.exportAll()], { type: "application/json" })) }, "Back up"),
        el("button.btn", { onclick: () => fileIn.click() }, "Restore"),
        el("button.btn.bad", { onclick: () => { if (confirm("Erase all progress, code and flashcard history?")) { S.resetAll(); toast("Reset"); location.hash = "#/"; route(); } } }, "Erase all")),
      fileIn),
    el("section.card",
      el("h3", "About"),
      el("p", "dbt Dojo teaches dbt with real Jinja and SQL Server SQL. It simulates dbt in your browser: models, ref/source, macros, tests, seeds, incremental models and a dbt-style terminal. Your T-SQL is checked for things SQL Server would reject, then translated so an in-browser database (DuckDB) can run it."),
      el("p.muted.small", "It's a simulator, not dbt itself. Try what you learn in a real project (like your dbt-demo repo) when you're at a computer."),
      el("p.muted.small", `Version ${APP_VERSION}. Not affiliated with dbt Labs.`)));
}

// ------------------------------------------------------------------ start

(async function main() {
  try {
    await loadCourse();
  } catch (e) {
    $view.replaceChildren(el("div.page", el("h2", "Couldn't load the course"), el("p", String(e.message || e)),
      el("p.muted", "If you're offline, open the app once while online so it can save itself for offline use.")));
    return;
  }
  window.addEventListener("hashchange", route);
  route();
  if (S.setting("autoStart")) setTimeout(() => startEngine().catch(() => {}), 800);
  if ("serviceWorker" in navigator && location.protocol !== "file:") {
    navigator.serviceWorker.register(`./sw.js`).catch((e) => console.warn("SW", e));
  }
})();
