// CodeMirror editor set up for a phone: line wrapping, big-enough text, Jinja + T-SQL
// highlighting, and a bar of buttons for the characters phone keyboards hide.
import {
  EditorState, EditorView, keymap, lineNumbers, highlightActiveLine, drawSelection, history,
  historyKeymap, defaultKeymap, indentWithTab, syntaxHighlighting, HighlightStyle, tags,
  indentOnInput, bracketMatching, closeBrackets, closeBracketsKeymap, autocompletion,
  completionKeymap, Compartment, StateEffect, StateField, Decoration, yamlLang, jinjaSqlLang,
  undo, redo, indentMore, indentLess, EditorSelection, searchKeymap,
} from "../vendor/vendor.js";

const style = HighlightStyle.define([
  { tag: tags.keyword, color: "var(--hl-keyword)", fontWeight: "600" },
  { tag: [tags.string, tags.special(tags.string)], color: "var(--hl-string)" },
  { tag: [tags.number, tags.bool, tags.null], color: "var(--hl-number)" },
  { tag: [tags.comment, tags.lineComment, tags.blockComment], color: "var(--hl-comment)", fontStyle: "italic" },
  { tag: [tags.function(tags.variableName), tags.standard(tags.name)], color: "var(--hl-func)" },
  { tag: [tags.typeName, tags.className], color: "var(--hl-type)" },
  { tag: [tags.operator, tags.punctuation, tags.bracket, tags.brace], color: "var(--hl-punct)" },
  { tag: [tags.propertyName, tags.attributeName, tags.definition(tags.propertyName)], color: "var(--hl-prop)" },
  { tag: [tags.variableName], color: "var(--fg)" },
  { tag: [tags.tagName, tags.processingInstruction, tags.special(tags.brace)], color: "var(--hl-jinja)", fontWeight: "600" },
]);

const theme = EditorView.theme({
  "&": { fontSize: "14px", height: "100%", backgroundColor: "var(--code-bg)", color: "var(--fg)" },
  ".cm-content": { fontFamily: "var(--mono)", caretColor: "var(--accent)", padding: "6px 0" },
  ".cm-gutters": { backgroundColor: "var(--code-bg)", color: "var(--muted)", border: "none" },
  ".cm-activeLine": { backgroundColor: "var(--active-line)" },
  ".cm-activeLineGutter": { backgroundColor: "transparent" },
  "&.cm-focused .cm-cursor": { borderLeftColor: "var(--accent)", borderLeftWidth: "2px" },
  "&.cm-focused .cm-selectionBackground, .cm-selectionBackground, ::selection": { backgroundColor: "var(--selection) !important" },
  ".cm-scroller": { overflow: "auto", lineHeight: "1.5" },
  ".cm-error-line": { backgroundColor: "var(--error-line)" },
  ".cm-tooltip": { backgroundColor: "var(--panel)", color: "var(--fg)", border: "1px solid var(--border)" },
  ".cm-tooltip-autocomplete ul li[aria-selected]": { backgroundColor: "var(--accent)", color: "var(--accent-fg)" },
});

// error line highlight
const setErrorLine = StateEffect.define();
const errorLineField = StateField.define({
  create: () => Decoration.none,
  update(deco, tr) {
    deco = deco.map(tr.changes);
    for (const e of tr.effects) {
      if (e.is(setErrorLine)) {
        if (!e.value || e.value > tr.state.doc.lines) return Decoration.none;
        const line = tr.state.doc.line(e.value);
        return Decoration.set([Decoration.line({ class: "cm-error-line" }).range(line.from)]);
      }
    }
    return tr.docChanged ? Decoration.none : deco;
  },
  provide: (f) => EditorView.decorations.from(f),
});

const DBT_COMPLETIONS = {
  variables: [
    { label: "ref", type: "function", detail: "ref('model')" },
    { label: "source", type: "function", detail: "source('src', 'table')" },
    { label: "config", type: "function", detail: "config(materialized='table')" },
    { label: "var", type: "function", detail: "var('name', default)" },
    { label: "is_incremental", type: "function", detail: "is_incremental()" },
    { label: "this", type: "variable" },
    { label: "target", type: "variable" },
    { label: "adapter", type: "variable" },
    { label: "dbt_utils", type: "namespace" },
    { label: "run_query", type: "function" },
    { label: "execute", type: "variable" },
    { label: "env_var", type: "function" },
    { label: "log", type: "function" },
  ],
};

export function languageFor(path) {
  if (/\.ya?ml$/.test(path)) return yamlLang();
  if (/\.csv$/.test(path)) return [];
  return jinjaSqlLang(DBT_COMPLETIONS);
}

export function createEditor(parent, { doc = "", path = "model.sql", readOnly = false, onChange, onRun } = {}) {
  const lang = new Compartment();
  const ro = new Compartment();
  const view = new EditorView({
    parent,
    state: EditorState.create({
      doc,
      extensions: [
        lineNumbers(),
        history(),
        drawSelection(),
        highlightActiveLine(),
        indentOnInput(),
        bracketMatching(),
        closeBrackets(),
        autocompletion({ activateOnTyping: true, icons: false }),
        syntaxHighlighting(style),
        EditorView.lineWrapping,
        EditorState.tabSize.of(4),
        theme,
        errorLineField,
        lang.of(languageFor(path)),
        ro.of([EditorState.readOnly.of(readOnly), EditorView.editable.of(!readOnly)]),
        keymap.of([
          { key: "Mod-Enter", run: () => { onRun && onRun(); return true; } },
          ...closeBracketsKeymap, ...defaultKeymap, ...historyKeymap, ...completionKeymap,
          ...searchKeymap, indentWithTab,
        ]),
        EditorView.updateListener.of((u) => { if (u.docChanged && onChange) onChange(u.state.doc.toString()); }),
        EditorView.contentAttributes.of({ autocapitalize: "off", autocorrect: "off", spellcheck: "false" }),
      ],
    }),
  });
  return {
    view,
    get value() { return view.state.doc.toString(); },
    set(text, newPath) {
      view.dispatch({
        changes: { from: 0, to: view.state.doc.length, insert: text },
        effects: newPath ? lang.reconfigure(languageFor(newPath)) : [],
      });
    },
    setReadOnly(flag) {
      view.dispatch({ effects: ro.reconfigure([EditorState.readOnly.of(flag), EditorView.editable.of(!flag)]) });
    },
    markLine(n) {
      view.dispatch({ effects: setErrorLine.of(n || null) });
      if (n && n <= view.state.doc.lines) {
        const line = view.state.doc.line(n);
        view.dispatch({ selection: { anchor: line.from }, scrollIntoView: true });
      }
    },
    focus() { view.focus(); },
    destroy() { view.destroy(); },
  };
}

/** Read-only highlighted code (compiled SQL, DDL). */
export function codeBlock(parent, text, path = "x.sql") {
  return createEditor(parent, { doc: text, path, readOnly: true });
}

// "§" marks where the cursor goes after inserting.
export const SNIPPETS = [
  { label: "{{ }}", text: "{{ § }}" },
  { label: "{% %}", text: "{% § %}" },
  { label: "ref", text: "{{ ref('§') }}" },
  { label: "source", text: "{{ source('ad', '§') }}" },
  { label: "config", text: "{{ config(materialized='§') }}" },
  { label: "if", text: "{% if § %}\n\n{% endif %}" },
  { label: "for", text: "{% for x in § %}\n\n{% endfor %}" },
  { label: "set", text: "{% set § = %}" },
  { label: "macro", text: "{% macro §() -%}\n\n{%- endmacro %}" },
  { label: "var", text: "{{ var('§') }}" },
  { label: "this", text: "{{ this }}" },
  { label: "is_incr", text: "{% if is_incremental() %}\n§\n{% endif %}" },
  { label: "{# #}", text: "{# § #}" },
  { label: "'", text: "'§'" },
  { label: "( )", text: "(§)" },
  { label: "[ ]", text: "[§]" },
  { label: ",", text: ", §" },
  { label: "_", text: "_§" },
  { label: "=", text: " = §" },
  { label: "<>", text: " <> §" },
  { label: "*", text: "*§" },
  { label: "|", text: " | §" },
  { label: "-", text: "-§" },
  { label: ":", text: ": §" },
];

const YAML_SNIPPETS = [
  { label: "- name:", text: "- name: §" },
  { label: "data_tests:", text: "data_tests:\n  - §" },
  { label: "unique", text: "- unique§" },
  { label: "not_null", text: "- not_null§" },
  { label: "accepted_values", text: "- accepted_values:\n    arguments:\n      values: [§]" },
  { label: "relationships", text: "- relationships:\n    arguments:\n      to: ref('§')\n      field: " },
  { label: "columns:", text: "columns:\n  - name: §" },
  { label: "' '", text: "'§'" },
  { label: "[ ]", text: "[§]" },
  { label: ":", text: ": §" },
  { label: "-", text: "- §" },
];

export function insertSnippet(ed, text) {
  const view = ed.view;
  const { from, to } = view.state.selection.main;
  const line = view.state.doc.lineAt(from);
  const indent = line.text.match(/^\s*/)[0];
  const t = text.replace(/\n/g, "\n" + indent);
  const at = t.indexOf("§");
  const clean = t.replace("§", "");
  view.dispatch({
    changes: { from, to, insert: clean },
    selection: EditorSelection.cursor(from + (at >= 0 ? at : clean.length)),
    scrollIntoView: true,
  });
  view.focus();
}

/** A horizontally scrolling bar of snippet buttons. Keeps the keyboard open. */
export function snippetBar(ed, getPath) {
  const bar = document.createElement("div");
  bar.className = "snippet-bar";
  const render = () => {
    const isYaml = /\.ya?ml$/.test(getPath());
    bar.replaceChildren();
    const tools = [
      { label: "↶", title: "Undo", run: () => undo(ed.view) },
      { label: "↷", title: "Redo", run: () => redo(ed.view) },
      { label: "⇥", title: "Indent", run: () => indentMore(ed.view) },
      { label: "⇤", title: "Outdent", run: () => indentLess(ed.view) },
    ];
    for (const t of tools) bar.append(button(t.label, t.run, t.title, "tool"));
    for (const s of isYaml ? YAML_SNIPPETS : SNIPPETS) bar.append(button(s.label, () => insertSnippet(ed, s.text)));
  };
  function button(label, run, title, cls) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    if (title) b.title = title;
    if (cls) b.className = cls;
    // pointerdown + preventDefault keeps focus (and the phone keyboard) in the editor
    b.addEventListener("pointerdown", (e) => { e.preventDefault(); run(); ed.view.focus(); });
    b.addEventListener("click", (e) => e.preventDefault());
    return b;
  }
  render();
  bar.refresh = render;
  return bar;
}
