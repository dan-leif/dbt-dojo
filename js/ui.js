import { marked } from "../vendor/vendor.js";

/** el('div.card#x', {onclick}, children...) */
export function el(spec, attrs, ...children) {
  if (attrs == null || typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs)) {
    if (attrs != null) children.unshift(attrs);
    attrs = {};
  }
  const m = spec.match(/^([a-z0-9-]+)?((?:[.#][\w-]+)*)$/i);
  const node = document.createElement(m[1] || "div");
  for (const part of (m[2] || "").match(/[.#][\w-]+/g) || []) {
    if (part[0] === ".") node.classList.add(part.slice(1));
    else node.id = part.slice(1);
  }
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "html") node.innerHTML = v;
    else if (k === "style" && typeof v === "object") Object.assign(node.style, v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

marked.setOptions({ gfm: true, breaks: false });

/** Markdown to HTML, with a copy button on each code block. */
export function md(src) {
  const box = el("div.md", { html: marked.parse(src || "") });
  box.querySelectorAll("pre").forEach((pre) => {
    const btn = el("button.copy", { type: "button", "aria-label": "Copy code" }, "Copy");
    btn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(pre.innerText);
        btn.textContent = "Copied";
      } catch { btn.textContent = "Can't copy"; }
      setTimeout(() => (btn.textContent = "Copy"), 1200);
    });
    pre.append(btn);
  });
  box.querySelectorAll("table").forEach((t) => t.replaceWith(el("div.table-wrap", t.cloneNode(true))));
  return box;
}

export function fmt(v) {
  if (v === null || v === undefined) return el("span.null", "NULL");
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : String(+v.toFixed(6));
  return String(v);
}

/** SSMS-style result grid. */
export function resultTable(columns, rows, total) {
  const head = el("tr", el("th.rownum", ""), columns.map((c) => el("th", c)));
  const body = rows.map((r, i) => el("tr", el("td.rownum", i + 1), r.map((v) => el("td", fmt(v)))));
  const note = total != null && total > rows.length ? el("div.muted.small", `Showing ${rows.length} of ${total} rows`)
    : el("div.muted.small", `${rows.length} row${rows.length === 1 ? "" : "s"}`);
  return el("div", el("div.table-wrap.grid", el("table.results", el("thead", head), el("tbody", body))), note);
}

export function toast(text, kind = "") {
  const t = el(`div.toast${kind ? "." + kind : ""}`, text);
  document.body.append(t);
  requestAnimationFrame(() => t.classList.add("show"));
  setTimeout(() => { t.classList.remove("show"); setTimeout(() => t.remove(), 300); }, 2600);
}

export function errorBox(err, { onLine } = {}) {
  if (!err) return null;
  const where = [err.path, err.line ? `line ${err.line}` : null].filter(Boolean).join(", ");
  return el("div.error-box",
    el("div.error-title", kindLabel(err.kind), where ? el("span.muted", " · " + where) : null),
    el("div.error-msg", err.message),
    err.hint ? el("div.error-hint", "💡 ", err.hint) : null,
    err.line && onLine ? el("button.link", { type: "button", onclick: () => onLine(err.line) }, `Go to line ${err.line}`) : null,
    err.trace ? el("details", el("summary", "Details"), el("pre.small", err.trace)) : null);
}

function kindLabel(k) {
  return ({ compile: "Jinja / compile error", sql: "SQL error", tsql: "SQL Server would reject this",
            config: "Project config error", dag: "Dependency error", internal: "Engine error" })[k] || "Error";
}

export const BELTS = [
  { name: "White belt", color: "#f4f4f4", at: 0 },
  { name: "Yellow belt", color: "#f5d90a", at: 3 },
  { name: "Orange belt", color: "#f5891f", at: 7 },
  { name: "Green belt", color: "#2fbf71", at: 11 },
  { name: "Blue belt", color: "#3b82f6", at: 15 },
  { name: "Brown belt", color: "#8b5a2b", at: 19 },
  { name: "Black belt", color: "#111111", at: 24 },
];

export function beltFor(points) {
  let b = BELTS[0];
  for (const x of BELTS) if (points >= x.at) b = x;
  const next = BELTS[BELTS.indexOf(b) + 1];
  return { ...b, next, points };
}

export function beltIcon(color, size = 22) {
  const svg = `<svg viewBox="0 0 32 20" width="${size}" height="${Math.round(size * 0.62)}" aria-hidden="true">
    <rect x="1" y="6" width="30" height="7" rx="2" fill="${color}" stroke="#0006" stroke-width="1"/>
    <path d="M14 9 L9 19 L13 19 L16 12 L19 19 L23 19 L18 9 Z" fill="${color}" stroke="#0006" stroke-width="1"/>
    <rect x="13" y="5" width="6" height="9" rx="1.5" fill="${color}" stroke="#0006" stroke-width="1"/></svg>`;
  return el("span.belt-icon", { html: svg });
}

export function download(name, blob) {
  const a = el("a", { href: URL.createObjectURL(blob), download: name });
  document.body.append(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
}
