// A small lineage graph: sources on the left, then each model one column to the right
// of everything it depends on.
const NS = "http://www.w3.org/2000/svg";
const COLORS = { source: "var(--dag-source)", seed: "var(--dag-seed)", model: "var(--dag-model)", test: "var(--dag-test)" };

export function drawDag(nodes, { onSelect, showTests = false } = {}) {
  const shown = nodes.filter((n) => showTests || n.kind !== "test");
  const byId = Object.fromEntries(shown.map((n) => [n.id, n]));
  const depth = {};
  const visiting = new Set();
  const d = (n) => {
    if (depth[n.id] != null) return depth[n.id];
    if (visiting.has(n.id)) return 0;
    visiting.add(n.id);
    const ups = (n.depends_on || []).map((u) => byId[u]).filter(Boolean);
    depth[n.id] = ups.length ? Math.max(...ups.map(d)) + 1 : 0;
    return depth[n.id];
  };
  shown.forEach(d);
  const cols = [];
  shown.forEach((n) => (cols[depth[n.id]] ||= []).push(n));
  cols.forEach((c) => c.sort((a, b) => a.kind.localeCompare(b.kind) || a.name.localeCompare(b.name)));
  const W = 150, H = 34, GX = 46, GY = 14, PAD = 10;
  const pos = {};
  cols.forEach((c, i) => c.forEach((n, j) => (pos[n.id] = { x: PAD + i * (W + GX), y: PAD + j * (H + GY) })));
  const width = PAD * 2 + cols.length * (W + GX) - GX;
  const height = PAD * 2 + Math.max(1, ...cols.map((c) => c.length)) * (H + GY) - GY;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${Math.max(width, 10)} ${Math.max(height, 10)}`);
  svg.setAttribute("width", Math.max(width, 10));
  svg.setAttribute("height", Math.max(height, 10));
  svg.classList.add("dag");
  for (const n of shown) {
    for (const u of n.depends_on || []) {
      if (!pos[u]) continue;
      const a = pos[u], b = pos[n.id];
      const p = document.createElementNS(NS, "path");
      const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x, y2 = b.y + H / 2, mx = (x1 + x2) / 2;
      p.setAttribute("d", `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`);
      p.setAttribute("class", "edge");
      svg.append(p);
    }
  }
  for (const n of shown) {
    const g = document.createElementNS(NS, "g");
    g.setAttribute("transform", `translate(${pos[n.id].x},${pos[n.id].y})`);
    g.setAttribute("class", "node " + n.kind);
    const r = document.createElementNS(NS, "rect");
    r.setAttribute("width", W); r.setAttribute("height", H); r.setAttribute("rx", 8);
    r.setAttribute("fill", COLORS[n.kind] || "var(--panel)");
    const t = document.createElementNS(NS, "text");
    t.setAttribute("x", 8); t.setAttribute("y", 14);
    t.textContent = n.name.length > 22 ? n.name.slice(0, 21) + "…" : n.name;
    const k = document.createElementNS(NS, "text");
    k.setAttribute("x", 8); k.setAttribute("y", 27); k.setAttribute("class", "kind");
    k.textContent = n.kind === "model" ? (n.materialized || "view") : n.kind;
    g.append(r, t, k);
    if (onSelect && n.path) g.addEventListener("click", () => onSelect(n));
    svg.append(g);
  }
  return svg;
}
