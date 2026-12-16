// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md, Text the console shows).
// A posting's text as stored keeps the escapes its board wrote into it, a backslash before a punctuation mark ("\-
// Build agents", "R\&D", "50\%"), and the review quotes it word for word, so Python's quote checks find it (issue 998,
// Robin, Dec 6: "what is the \- in the required items, not good"). The console shows the mark without its backslash;
// what is stored, and what the checks compare, is never changed. A requirement is one item of the posting's list, so
// the list's own marker at its start ("\- ", "- ", "* ", "• ") is dropped from it as well.

/** A backslash before an ASCII punctuation mark, as Markdown and LaTeX escape one. */
const ESCAPE = /\\([!-/:-@[-`{-~])/g;

/** The text as the console shows it: each escaped punctuation mark without its backslash; any other text as it is. */
export function unescaped(text: string): string;
export function unescaped(text: string | null): string | null;
export function unescaped(text: string | null): string | null {
  return text === null ? null : text.replace(ESCAPE, "$1");
}

/** A list's marker at the start of an item, escaped or not, and the space after it. */
const MARKER = /^\s*\\?[-*+\u2022]\s+/;

/** A requirement as the console shows it: its list marker dropped, then unescaped. */
export function requirementText(text: string): string;
export function requirementText(text: string | null): string | null;
export function requirementText(text: string | null): string | null {
  return text === null ? null : unescaped(text.replace(MARKER, ""));
}
