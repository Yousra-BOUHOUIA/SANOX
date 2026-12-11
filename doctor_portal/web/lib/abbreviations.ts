import type { AbbreviationDictionary } from "./types";

// Same matching rules as report_generator.AbbreviationIndex.find: whole token, case-sensitive,
// and a number right before it means an amount ("3 000 DA"), not an abbreviation.
const AMOUNT_BEFORE = /\d[\d.   ]*$/;

export interface AbbrMatcher {
  dict: AbbreviationDictionary;
  pattern: RegExp | null;
}

export function matcher(dict: AbbreviationDictionary): AbbrMatcher {
  const keys = Object.keys(dict).sort((a, b) => b.length - a.length);
  if (!keys.length) return { dict, pattern: null };
  const escaped = keys.map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  return { dict, pattern: new RegExp(`(?<![\\p{L}\\p{N}_/°])(${escaped})(?![\\p{L}\\p{N}_/°])`, "gu") };
}

export interface Piece {
  text: string;
  abbr?: string;
}

export function split(text: string, m: AbbrMatcher | null): Piece[] {
  if (!m?.pattern || !text) return [{ text }];
  const out: Piece[] = [];
  let last = 0;
  for (const hit of text.matchAll(m.pattern)) {
    const start = hit.index ?? 0;
    if (AMOUNT_BEFORE.test(text.slice(0, start))) continue;
    if (start > last) out.push({ text: text.slice(last, start) });
    out.push({ text: hit[1], abbr: hit[1] });
    last = start + hit[1].length;
  }
  if (last < text.length) out.push({ text: text.slice(last) });
  return out;
}

export function find(text: string, m: AbbrMatcher | null): string[] {
  return [...new Set(split(text, m).flatMap((p) => (p.abbr ? [p.abbr] : [])))];
}

export const KEEP = "__keep__";
