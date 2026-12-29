/** A search in plain words with a choice beside it. `typed` holds searches that use commands such as `type:pdf`. */
export interface Term { text: string; how: "anywhere" | "whole" | "typed" }

const PART = /(-?)(?:([a-z]+):)?("[^"]*"|\S+)/gi;
const COMMANDS = /(?:^|\s)-?(?:word|owner|with|to|several|group|type|is|in):/i;

export function readTerm(saved: string): Term {
  const parts = [...saved.matchAll(PART)];
  if (parts.length && parts.every(([, minus, key]) => !minus && key?.toLowerCase() === "word"))
    return { text: parts.map((part) => part[3]).join(" "), how: "whole" };
  return { text: saved, how: COMMANDS.test(saved) ? "typed" : "anywhere" };
}

export function writeTerm({ text, how }: Term): string {
  if (how !== "whole") return text.trim();
  return (text.match(/"[^"]*"|\S+/g) ?? []).map((word) => `word:${word}`).join(" ");
}

export function termLabel(saved: string): string {
  const { text, how } = readTerm(saved);
  return how === "whole" ? `${text} (whole word)` : text;
}

/** Splits pasted text at commas and new lines. Commas inside quotation marks stay. */
export const splitTerms = (text: string): string[] =>
  (text.match(/(?:[^,\n"]|"[^"\n]*"|")+/g) ?? []).map((term) => term.trim()).filter(Boolean);
