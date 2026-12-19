// Runs the Python engine (Pyodide: Python compiled to WebAssembly) off the main thread.
// A module worker: Pyodide 314 doesn't support classic workers.
// Big downloads are kept in Cache Storage so the engine works offline after the first load.
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";
const CACHE = "dojo-pyodide-v314.0.8";
const ROOT = new URL("../", self.location.href);
const VERSION = new URL(self.location.href).searchParams.get("v") || "dev";

const realFetch = self.fetch.bind(self);
async function cachedFetch(input, init) {
  const url = input instanceof Request ? input.url : String(input);
  if (!url.startsWith(PYODIDE) || !self.caches) return realFetch(input, init);
  const cache = await caches.open(CACHE);
  const hit = await cache.match(url);
  if (hit) return hit;
  const res = await realFetch(input, init);
  if (res.ok) await cache.put(url, res.clone());
  return res;
}
self.fetch = cachedFetch;

const status = (text, pct) => postMessage({ type: "status", text, pct });

let handle = null;
let ready = null;

async function boot() {
  status("Downloading Python (first time only)", 5);
  // warm the cache for the files loaded with import(), so the service worker can serve them offline
  await Promise.all(["pyodide.mjs", "pyodide.asm.mjs"].map((f) => cachedFetch(PYODIDE + f).catch(() => null)));
  const { loadPyodide } = await import(PYODIDE + "pyodide.mjs");
  const py = await loadPyodide({ indexURL: PYODIDE, stdout: () => {}, stderr: (s) => console.warn(s) });
  status("Loading Jinja, DuckDB and YAML", 40);
  await py.loadPackage(["jinja2", "duckdb", "pyyaml", "pytz"], { messageCallback: () => {} });
  status("Loading the T-SQL translator", 75);
  const whl = await (await realFetch(new URL("vendor/sqlglot-30.41.0-py3-none-any.whl", ROOT))).arrayBuffer();
  py.unpackArchive(whl, "wheel");
  status("Starting the engine", 85);
  const src = await (await realFetch(new URL(`engine/dojo_engine.py?v=${VERSION}`, ROOT))).text();
  py.FS.mkdirTree("/home/pyodide/dojo");
  py.FS.writeFile("/home/pyodide/dojo/dojo_engine.py", src);
  py.runPython("import sys; sys.path.insert(0, '/home/pyodide/dojo'); import dojo_engine");
  handle = py.runPython("dojo_engine.handle");
  return py;
}

self.onmessage = async (ev) => {
  const { id, method, payload } = ev.data;
  try {
    if (method === "boot") {
      ready ||= boot();
      await ready;
      const out = JSON.parse(handle("init", JSON.stringify(payload)));
      status("Ready", 100);
      postMessage({ id, result: out });
      return;
    }
    await ready;
    const out = handle(method, JSON.stringify(payload));
    postMessage({ id, result: JSON.parse(out) });
  } catch (e) {
    postMessage({ id, result: { ok: false, error: { message: String(e && e.message || e), kind: "internal" } } });
    if (method === "boot") { ready = null; status("Couldn't start: " + (e && e.message || e), -1); }
  }
};
