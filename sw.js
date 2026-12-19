// Service worker: keeps the app usable offline.
// App files: served from cache, refreshed in the background (bump VERSION to force).
// Pyodide from the CDN: cache-first (the engine worker also stores it in its own cache).
const VERSION = "2026.12.19-1";
const APP_CACHE = `dojo-app-${VERSION}`;
const SHELL = [
  "./", "index.html", "manifest.webmanifest", "css/app.css",
  "js/app.js", "js/content.js", "js/editor.js", "js/engine.js", "js/engine-worker.js", "js/store.js", "js/ui.js", "js/dag.js",
  "vendor/vendor.js", "vendor/sqlglot-30.41.0-py3-none-any.whl", "engine/dojo_engine.py",
  "icons/icon.svg", "icons/icon-192.png", "icons/icon-512.png",
  "content/course.yml", "content/flashcards.yml", "content/cheatsheet.md",
  "content/data/raw_ad_users.csv", "content/data/raw_ad_groups.csv", "content/data/raw_ad_group_members.csv",
];

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(APP_CACHE);
    await cache.addAll(SHELL);
    // lessons, exercises and library files are listed in course.yml
    try {
      const course = await (await fetch("content/course.yml")).text();
      const ids = (key) => {
        const m = course.split(new RegExp(`^${key}:\\s*$`, "m"))[1] || "";
        return [...m.split(/^\S/m)[0].matchAll(/^\s+-\s+([\w-]+)\s*$/gm)].map((x) => x[1]);
      };
      const extra = [
        ...ids("lessons").map((i) => `content/lessons/${i}.md`),
        ...ids("exercises").map((i) => `content/exercises/${i}.yml`),
        "content/library/dbt_project.yml", "content/library/models/sources.yml", "content/library/seeds/department_map.csv",
        "content/library/models/staging/stg_ad_users.sql", "content/library/models/staging/stg_ad_group_members.sql",
      ];
      await cache.addAll(extra);
    } catch (e) { /* offline install: the rest is cached on first use */ }
    self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const k of await caches.keys()) if (k.startsWith("dojo-app-") && k !== APP_CACHE) await caches.delete(k);
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.hostname === "cdn.jsdelivr.net") {
    event.respondWith((async () => {
      const hit = await caches.match(req.url);
      if (hit) return hit;
      const res = await fetch(req);
      if (res.ok) (await caches.open("dojo-pyodide-v314.0.8")).put(req.url, res.clone());
      return res;
    })());
    return;
  }
  if (url.origin !== location.origin) return;
  // stale-while-revalidate, ignoring ?v= cache-busting params
  event.respondWith((async () => {
    const cache = await caches.open(APP_CACHE);
    const key = url.origin + url.pathname;
    const hit = await cache.match(key);
    const fresh = fetch(req).then((res) => { if (res.ok) cache.put(key, res.clone()); return res; }).catch(() => null);
    if (hit) { event.waitUntil(fresh); return hit; }
    const res = await fresh;
    if (res) return res;
    if (req.mode === "navigate") return (await cache.match(new URL("index.html", location.href).href)) || Response.error();
    return Response.error();
  })());
});
