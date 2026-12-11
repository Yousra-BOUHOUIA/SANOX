"use client";

import { KEEP, split } from "@/lib/abbreviations";
import { useDoctor } from "../DoctorContext";

/** Text with known abbreviations marked. An ambiguous one is never expanded unless the doctor chose a meaning. */
export function AbbrText({ text, choices }: { text: string; choices?: Record<string, string> }) {
  const { abbr } = useDoctor();
  return (
    <>
      {split(text, abbr).map((piece, i) => {
        if (!piece.abbr) return piece.text;
        const meanings = abbr!.dict[piece.abbr] ?? [];
        const chosen = choices?.[piece.abbr];
        if (meanings.length === 1) return <abbr key={i} title={meanings[0].meaning}>{piece.text}</abbr>;
        const title = chosen && chosen !== KEEP
          ? `${chosen} (sens choisi par le médecin)`
          : `Plusieurs sens : ${meanings.map((m) => m.meaning).join(" / ")}. À préciser.`;
        return (
          <abbr key={i} title={title} className={chosen ? undefined : "text-warn"}>{piece.text}</abbr>
        );
      })}
    </>
  );
}
