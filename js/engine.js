// Talks to the engine worker. Every call returns a Promise of the engine's JSON reply.
import { bronzeTables } from "./content.js";

export const APP_VERSION = "2026.12.19-1";

let worker = null;
let seq = 0;
const pending = new Map();
const listeners = new Set();
export const engineState = { status: "idle", text: "Engine not loaded", pct: 0 };
let booting = null;

function emit() { listeners.forEach((f) => f(engineState)); }
export function onEngine(f) { listeners.add(f); f(engineState); return () => listeners.delete(f); }

function call(method, payload) {
  return new Promise((resolve) => {
    const id = ++seq;
    pending.set(id, resolve);
    worker.postMessage({ id, method, payload });
  });
}

export function startEngine() {
  if (booting) return booting;
  worker = new Worker(new URL(`./engine-worker.js?v=${APP_VERSION}`, import.meta.url), { type: "module" });
  worker.onmessage = (ev) => {
    const m = ev.data;
    if (m.type === "status") {
      engineState.text = m.text;
      engineState.pct = m.pct;
      engineState.status = m.pct >= 100 ? "ready" : m.pct < 0 ? "error" : "loading";
      emit();
      return;
    }
    const r = pending.get(m.id);
    if (r) { pending.delete(m.id); r(m.result); }
  };
  engineState.status = "loading"; engineState.text = "Starting"; engineState.pct = 1; emit();
  booting = (async () => {
    const bronze = await bronzeTables();
    const out = await call("boot", { bronze });
    if (!out.ok) {
      engineState.status = "error"; engineState.text = out.error?.message || "Engine failed to start"; emit();
      booting = null; worker.terminate(); worker = null;
      throw new Error(engineState.text);
    }
    engineState.versions = out;
    return out;
  })();
  return booting;
}

async function run(method, payload) {
  await startEngine();
  return call(method, payload);
}

export const engine = {
  compile: (files, path) => run("compile", { files, path }),
  preview: (files, path, opts = {}) => run("preview", { files, path, ...opts }),
  command: (files, cmd, opts = {}) => run("command", { files, cmd, ...opts }),
  query: (sql, limit = 200) => run("query", { sql, limit }),
  dag: (files) => run("dag", { files }),
  check: (spec) => run("check", spec),
  zip: (files, folder) => run("zip", { files, folder }),
};
