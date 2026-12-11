"use client";

import { find, KEEP } from "@/lib/abbreviations";
import type { AbbreviationEntry } from "@/lib/types";
import { useDoctor } from "../DoctorContext";
import { useBrief } from "./BriefContext";

/** Every abbreviation in the brief, generated text and the doctor's own writing alike. */
export function useAbbreviations(): AbbreviationEntry[] {
  const { abbr } = useDoctor();
  const { report, draft } = useBrief();
  const out = new Map(report.abbreviations.map((a) => [a.abbreviation, a]));
  if (!abbr) return [...out.values()];
  const texts = [draft.headline ?? "", draft.note ?? "", ...Object.values(draft.edits ?? {}), ...(draft.exam_items ?? [])];
  for (const key of texts.flatMap((t) => find(t, abbr))) {
    if (out.has(key)) continue;
    const meanings = [...(abbr.dict[key] ?? [])].sort(
      (a, b) => Number(!a.categories.includes(report.category)) - Number(!b.categories.includes(report.category)));
    out.set(key, { abbreviation: key, ambiguous: meanings.length > 1, meanings, expansion: meanings.length === 1 ? meanings[0].meaning : null });
  }
  return [...out.values()];
}

export function Abbreviations({ entries, highlight }: { entries: AbbreviationEntry[]; highlight: string[] }) {
  const { draft, change, locked } = useBrief();
  const choices = draft.abbreviation_choices ?? {};
  if (!entries.length) return null;

  return (
    <section id="sec-abbreviations" aria-labelledby="abbr-title" className="scroll-mt-20 border-t border-border px-7 py-5 max-md:px-5">
      <h2 id="abbr-title" className="t-section mb-3">Abréviations</h2>
      <ul className="m-0 grid list-none gap-2 p-0 text-[13.5px]">
        {entries.map((a) => {
          const chosen = choices[a.abbreviation];
          const needsChoice = a.ambiguous && !chosen;
          return (
            <li key={a.abbreviation}
              className={`flex flex-wrap items-center gap-2 rounded-lg ${highlight.includes(a.abbreviation) && needsChoice ? "bg-warning/10 p-1.5 ring-1 ring-warning" : ""}`}>
              <code className={`rounded-chip px-1.5 py-px font-sans text-[13.5px] font-semibold ${a.ambiguous ? "bg-warning/15 text-warn" : "bg-muted"}`}>
                {a.abbreviation}
              </code>
              {!a.ambiguous ? (
                <span>{a.expansion}</span>
              ) : locked ? (
                <span>{chosen === KEEP ? "laissée sans développement" : chosen ?? "sens non précisé"}</span>
              ) : (
                <>
                  <span className="text-muted-foreground">{needsChoice ? "Plusieurs sens, à préciser :" : "Sens retenu :"}</span>
                  {a.meanings.map((m) => (
                    <button key={m.meaning} type="button" aria-pressed={chosen === m.meaning}
                      onClick={() => change({ abbreviation_choices: { [a.abbreviation]: m.meaning } })}
                      className={`h-[26px] rounded-lg border px-2.5 text-[12.5px] ${chosen === m.meaning ? "border-primary font-semibold text-primary" : "border-border bg-card hover:border-border-strong"}`}>
                      {m.meaning}
                    </button>
                  ))}
                  <button type="button" aria-pressed={chosen === KEEP}
                    onClick={() => change({ abbreviation_choices: { [a.abbreviation]: KEEP } })}
                    className={`h-[26px] rounded-lg border px-2.5 text-[12.5px] ${chosen === KEEP ? "border-primary font-semibold text-primary" : "border-dashed border-border-strong text-muted-foreground"}`}>
                    Laisser tel quel
                  </button>
                </>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
