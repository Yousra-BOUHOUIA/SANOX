"use client";

import type { Fact } from "@/lib/types";
import { AbbrText } from "./AbbrText";
import { InlineEdit } from "./InlineEdit";
import { useBrief } from "./BriefContext";

// The generated sentence for a "no" or "doesn't know" answer adds nothing to the status itself.
const GENERIC = /^(réponse négative|information inconnue|ne sait pas)/i;

export function generatedText(f: Fact): string {
  if (f.summary == null) return "";
  if ((f.status === "denied" || f.status === "unknown") && GENERIC.test(f.summary)) return f.status_label ?? f.summary;
  return f.summary;
}

export function FactRow({ fact, compact = false }: { fact: Fact; compact?: boolean }) {
  const { draft, change, locked } = useBrief();

  const edit = draft.edits?.[fact.id];
  const generated = generatedText(fact);
  const shown = edit ?? generated;
  const pendingSummary = fact.summary == null;
  // "Essoufflement · Essoufflement" says it twice; the label alone is enough.
  const sameAsLabel = shown.trim().toLowerCase() === fact.label.toLowerCase();
  const tone =
    edit ? "" :
    fact.status === "denied" ? "font-semibold" :
    fact.status === "unknown" ? "italic text-muted-foreground" :
    fact.status === "uncertain" || fact.status === "unclear" ? "text-warn" : "";

  const save = (text: string) =>
    change({ edits: { [fact.id]: text === generated ? "" : text } }, `${fact.label} modifié`);

  return (
    <div className={`grid items-start gap-x-4 gap-y-1 border-t border-border py-2.5 first:border-t-0 ${
      compact ? "grid-cols-1" : "grid-cols-[190px_minmax(0,1fr)] max-md:grid-cols-1"}`}>
      <dt className={`text-[13.5px] text-muted-foreground ${compact ? "hidden" : "pt-px"}`}>{fact.label}</dt>
      <dd className="min-w-0">
        {compact && !sameAsLabel && <span className="mr-1 text-[13.5px] text-muted-foreground">{fact.label} ·</span>}
        <InlineEdit value={shown} onSave={save} locked={locked} label={fact.label} className={tone}>
          {pendingSummary && !edit ? (
            <span className="italic text-muted-foreground">Synthèse en attente</span>
          ) : (
            <AbbrText text={shown} choices={draft.abbreviation_choices} />
          )}
        </InlineEdit>
        {edit && (
          <span className="ml-2 text-[12.5px] text-warn">
            modifié
            {!locked && (
              <button type="button" className="ml-1.5 underline" onClick={() => change({ edits: { [fact.id]: "" } }, `${fact.label} rétabli`)}>
                Rétablir
              </button>
            )}
          </span>
        )}
      </dd>
    </div>
  );
}
