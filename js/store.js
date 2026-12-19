// Progress and work, saved in this browser's localStorage. Nothing leaves the phone.
const KEY = "dbt-dojo:v1";

const empty = () => ({
  lessons: {},     // id -> {done: bool, score: n, total: n}
  exercises: {},   // id -> {code: string, passed: bool, opened: bool}
  cards: {},       // id -> {box: 0-5, due: "YYYY-MM-DD", seen: n}
  scratch: null,   // {files: {path: text}, open: path}
  settings: {},
});

let state = load();

function load() {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? { ...empty(), ...JSON.parse(raw) } : empty();
  } catch {
    return empty();
  }
}

let timer = null;
export function save() {
  clearTimeout(timer);
  timer = setTimeout(() => {
    try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) { console.warn("save failed", e); }
  }, 150);
}

export const store = new Proxy({}, { get: (_, k) => state[k] });

export function lesson(id) { return (state.lessons[id] ||= {}); }
export function exercise(id) { return (state.exercises[id] ||= {}); }
export function card(id) { return (state.cards[id] ||= { box: 0, due: null, seen: 0 }); }
export function setScratch(s) { state.scratch = s; save(); }
export function setting(k, v) {
  if (v === undefined) return state.settings[k];
  state.settings[k] = v; save();
}

export function exportAll() { return JSON.stringify(state, null, 1); }
export function importAll(json) { state = { ...empty(), ...JSON.parse(json) }; save(); }
export function resetAll() { state = empty(); localStorage.removeItem(KEY); }
