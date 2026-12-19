// Everything the app needs from npm, bundled into ../vendor/vendor.js by build-vendor.mjs.
export { EditorState, StateField, StateEffect, Compartment, EditorSelection } from "@codemirror/state";
export { EditorView, keymap, lineNumbers, highlightActiveLine, highlightActiveLineGutter, drawSelection,
         Decoration, placeholder } from "@codemirror/view";
export { defaultKeymap, history, historyKeymap, indentWithTab, undo, redo, indentMore, indentLess } from "@codemirror/commands";
export { syntaxHighlighting, defaultHighlightStyle, HighlightStyle, indentOnInput, bracketMatching,
         LanguageSupport, foldGutter } from "@codemirror/language";
export { closeBrackets, closeBracketsKeymap, autocompletion, completionKeymap } from "@codemirror/autocomplete";
export { searchKeymap, highlightSelectionMatches } from "@codemirror/search";
export { tags } from "@lezer/highlight";
export { yaml as yamlLang } from "@codemirror/lang-yaml";
export { marked } from "marked";
export { load as yamlLoad } from "js-yaml";

import { parseMixed } from "@lezer/common";
import { LanguageSupport } from "@codemirror/language";
import { jinjaLanguage, jinjaCompletionSource, closePercentBrace } from "@codemirror/lang-jinja";
import { MSSQL } from "@codemirror/lang-sql";

// Jinja on the outside, SQL Server SQL in the text between the tags.
const sqlParser = MSSQL.language.parser;
const jinjaSql = jinjaLanguage.configure({
  wrap: parseMixed((node) =>
    node.type.isTop ? { parser: sqlParser, overlay: (n) => n.type.name === "Text" } : null),
});

export function jinjaSqlLang(completions = {}) {
  return new LanguageSupport(jinjaSql, [
    jinjaSql.data.of({ autocomplete: jinjaCompletionSource(completions) }),
    closePercentBrace,
  ]);
}
