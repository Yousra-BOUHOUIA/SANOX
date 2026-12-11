"use client";

import { useState } from "react";
import { plural } from "@/lib/format";
import type { ChronologySection, CoverageSection, FactsSection, GroupsSection, ProfileBlock, RecordSection, Section } from "@/lib/types";
import { Icon } from "../Icon";
import { AbbrText } from "./AbbrText";
import { FactRow } from "./FactRow";
import { useBrief } from "./BriefContext";
import { NoteBlock } from "./NoteBlock";

export function SectionBody({ section }: { section: Section }) {
  switch (section.kind) {
    case "facts": return <FactsBlock section={section} />;
    case "groups": return <GroupsBlock section={section} />;
    case "chronology": return <ChronologyBlock section={section} />;
    case "record": return <RecordBlock section={section} />;
    case "coverage": return <CoverageBlock section={section} />;
    case "note": return <NoteBlock />;
  }
}

function Empty({ text }: { text?: string }) {
  return <p className="text-[13.5px] text-muted-foreground">{text ?? "Rien à afficher."}</p>;
}

function FactsBlock({ section }: { section: FactsSection }) {
  return (
    <>
      {section.escalation_reason && (
        <p className="mb-3 rounded-[10px] bg-destructive/10 px-3 py-2 text-[13.5px] font-semibold text-destructive">
          Entretien orienté en urgence : {section.escalation_reason}
        </p>
      )}
      {section.facts.length ? (
        <dl className="m-0">{section.facts.map((f) => <FactRow key={f.id} fact={f} />)}</dl>
      ) : !section.escalation_reason && <Empty text={section.empty} />}
    </>
  );
}

function ChronologyBlock({ section }: { section: ChronologySection }) {
  const { draft } = useBrief();
  const [open, setOpen] = useState<string | null>(null);
  if (!section.events.length) return <Empty text={section.empty} />;
  return (
    <ol className="m-0 list-none p-0">
      {section.events.map((e, i) => {
        const expanded = open === e.id;
        const last = i === section.events.length - 1;
        return (
          <li key={e.id} className="grid grid-cols-[112px_20px_minmax(0,1fr)] gap-x-3 max-sm:grid-cols-[76px_20px_minmax(0,1fr)]">
            <span className={`pt-1 text-right text-[13.5px] ${e.when ? "text-muted-foreground" : "text-muted-foreground/80"}`}>
              {e.when ?? "date inconnue"}
            </span>
            <span className="relative flex justify-center" aria-hidden="true">
              <span className="relative z-10 mt-1.5 size-3.5 rounded-full border-[1.5px] border-dashed border-muted-foreground bg-card" />
              {!last && <span className="absolute top-6 bottom-1 w-px bg-border-strong/40" />}
            </span>
            <div className={`min-w-0 ${last ? "" : "pb-4"}`}>
              <button type="button" aria-expanded={expanded} onClick={() => setOpen(expanded ? null : e.id)}
                className={`flex w-full items-start gap-3 rounded-card px-2 py-1 text-left transition-colors -ml-2 ${expanded ? "bg-muted" : "hover:bg-muted/60"}`}>
                <span className="min-w-0 flex-1">
                  <span className="block text-[18px] leading-snug font-semibold"><AbbrText text={e.title} choices={draft.abbreviation_choices} /></span>
                  {e.detail && <span className="mt-1 block text-[15px] text-foreground/80"><AbbrText text={e.detail} choices={draft.abbreviation_choices} /></span>}
                  <span className="mt-0.5 block text-[13.5px] text-muted-foreground">non confirmé par le patient</span>
                </span>
                <Icon name={expanded ? "chevronUp" : "chevronDown"} className="mt-1 size-4 text-muted-foreground" />
              </button>
              {expanded && (
                <p className="mt-2 rounded-card bg-muted px-4 py-3 text-[13.5px]">
                  <span className="block text-[13.5px] text-muted-foreground">Construit à partir de</span>
                  {e.sources.join(", ")}
                </p>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function GroupsBlock({ section }: { section: GroupsSection }) {
  const groups = section.groups.filter((g) => g.facts.length);
  if (!groups.length) return <Empty text={section.empty} />;
  return (
    <div className={`grid gap-x-8 gap-y-4 ${groups.length > 1 ? "md:grid-cols-2" : ""}`}>
      {groups.map((g) => (
        <div key={g.key} className={g.key === "reported" && groups.length > 2 ? "md:col-span-2" : undefined}>
          <h3 className="mb-1 text-[13.5px] font-semibold text-muted-foreground">
            {g.title} <span className="font-normal">· {g.facts.length}</span>
          </h3>
          <dl className="m-0">{g.facts.map((f) => <FactRow key={f.id} fact={f} compact />)}</dl>
        </div>
      ))}
    </div>
  );
}

function ProfileRow({ block }: { block: ProfileBlock }) {
  const { draft } = useBrief();
  return (
    <>
      <dt className="border-t border-border py-2.5 text-[13.5px] text-muted-foreground">{block.title}</dt>
      <dd className="m-0 border-t border-border py-2.5 text-[13.5px]">
        {block.items.length ? (
          <span className="flex flex-wrap gap-1.5">
            {block.items.map((it, i) => (
              <span key={i} className={`inline-flex items-center gap-1.5 rounded-chip px-2.5 py-0.5 text-[13.5px] ${
                it.flag ? "bg-warning/15 text-warn" : "bg-muted"}`}>
                <AbbrText text={it.text} choices={draft.abbreviation_choices} />
                {it.detail && <small className="text-[12.5px] text-muted-foreground">{it.detail}</small>}
                {it.flag && <small className="text-[12.5px] font-semibold">écart signalé</small>}
              </span>
            ))}
          </span>
        ) : (
          <span className="text-muted-foreground">{block.empty ?? "Non renseigné"}</span>
        )}
      </dd>
    </>
  );
}

function RecordBlock({ section }: { section: RecordSection }) {
  return (
    <>
      <p className="-mt-1.5 mb-3 text-[13.5px] text-muted-foreground">{section.note}</p>
      <dl className="m-0 grid grid-cols-[190px_minmax(0,1fr)] gap-x-4 max-md:grid-cols-1 [&>*:nth-child(-n+2)]:border-t-0">
        {section.profile.map((b) => <ProfileRow key={b.key} block={b} />)}
      </dl>
      {section.folded.length > 0 && (
        <details className="group mt-3 rounded-card border border-dashed border-border text-[13.5px] open:bg-muted/40">
          <summary className="flex cursor-pointer list-none items-center gap-3 px-3.5 py-2.5 [&::-webkit-details-marker]:hidden">
            <span className="min-w-0 flex-1">
              <span className="block text-[13.5px] font-semibold">
                Autres éléments du dossier <span className="font-normal text-muted-foreground">({section.folded.length})</span>
              </span>
              <span className="block truncate text-[13.5px] text-muted-foreground">
                Moins utiles pour votre spécialité : {section.folded.map((b) => b.title.toLowerCase()).join(", ")}
              </span>
            </span>
            <Icon name="chevronDown" className="size-4 text-muted-foreground transition-transform group-open:rotate-180" />
          </summary>
          <dl className="m-0 grid grid-cols-[190px_minmax(0,1fr)] gap-x-4 px-3.5 pb-2 max-md:grid-cols-1 [&>*:nth-child(-n+2)]:border-t-0">
            {section.folded.map((b) => <ProfileRow key={b.key} block={b} />)}
          </dl>
        </details>
      )}
    </>
  );
}

function CoverageBlock({ section }: { section: CoverageSection }) {
  const { counts } = section;
  const lists = [
    { title: "Refusé par le patient", items: section.refused },
    { title: "Non abordé", items: section.skipped },
    { title: "Question restée sans réponse", items: section.unanswered },
  ].filter((l) => l.items.length);

  return (
    <>
      <p className="mb-3.5 flex flex-wrap gap-x-7 gap-y-2 text-[13.5px]">
        <span><b className="mr-1.5 text-[18px] font-semibold">{counts.answered}</b>informations recueillies</span>
        {counts.unknown > 0 && <span><b className="mr-1.5 text-[18px] font-semibold">{counts.unknown}</b>« ne sait pas »</span>}
        <span><b className="mr-1.5 text-[18px] font-semibold">{counts.refused + counts.skipped + counts.unanswered}</b>manquantes</span>
        <span className="text-muted-foreground">{section.closing_label}{section.incomplete_reason ? ` · ${section.incomplete_reason}` : ""}</span>
      </p>
      {lists.length > 0 ? (
        <dl className="m-0 grid grid-cols-[190px_minmax(0,1fr)] gap-x-4 text-[13.5px] max-md:grid-cols-1 [&>div:first-child>*]:border-t-0">
          {lists.map((l) => (
            <div key={l.title} className="contents">
              <dt className="border-t border-border py-2 text-muted-foreground">{l.title}</dt>
              <dd className="m-0 border-t border-border py-2">
                {l.items.map((it) => it.note ? `${it.label} (${it.note})` : it.label).join(" ; ")}
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="text-[13.5px] text-muted-foreground">Rien n&apos;a été refusé ni laissé de côté pendant l&apos;entretien.</p>
      )}
    </>
  );
}

