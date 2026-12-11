"use client";

import { time } from "@/lib/format";
import type { Attention, Report } from "@/lib/types";
import { AbbrText } from "./AbbrText";
import { InlineEdit } from "./InlineEdit";
import { useBrief } from "./BriefContext";

const PROVENANCE: Record<string, string> = {
  gemma: "Motif rédigé par Gemma à partir de la synthèse",
  composed: "Motif composé à partir de la synthèse française",
  doctor: "Motif écrit par le médecin",
};

export function SheetHead({ ticket, arrivedAt }: { ticket: string; arrivedAt: string }) {
  const { report, draft, change, locked } = useBrief();
  const h = report.header;
  const headline = draft.headline || report.headline.text;

  return (
    <header className="border-b border-border px-7 pt-6 pb-5 max-md:px-5">
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13.5px] text-muted-foreground">
        <strong className="text-[13.5px] font-semibold text-foreground">{ticket}</strong>
        <span>arrivé à {time(arrivedAt)}</span>
        <span className="tag">{report.category_label}</span>
        <span>{h.closing_label}{h.incomplete_reason ? ` (${h.incomplete_reason})` : ""}</span>
      </p>

      <p className="mt-4 mb-2.5 flex flex-wrap items-baseline gap-x-4 gap-y-1.5 text-[13.5px]">
        {h.full_name && <bdi dir="auto" className="text-[20px] font-semibold tracking-[-0.01em]">{h.full_name}</bdi>}
        <span className={h.full_name ? "text-[13.5px] text-muted-foreground" : "text-[15px] font-semibold"}>
          {h.age_sex ?? "Âge et sexe non renseignés"}
          {h.date_of_birth && <> · né(e) le {new Date(h.date_of_birth).toLocaleDateString("fr-FR")}</>}
        </span>
        {h.patient_id && <span className="text-[13.5px] tabular-nums text-muted-foreground">{h.patient_id}</span>}
        <Allergies header={h} />
      </p>

      <h1 className="t-title">
        <InlineEdit value={headline} locked={locked} label="Motif de consultation" className="leading-snug"
          onSave={(t) => change({ headline: t === report.headline.text ? "" : t }, "Motif modifié")}>
          <AbbrText text={headline} choices={draft.abbreviation_choices} />
        </InlineEdit>
      </h1>
      <p className="mt-1.5 flex flex-wrap items-center gap-2.5 text-[12.5px] text-muted-foreground">
        {draft.headline ? (
          <>
            Motif corrigé par vous
            {!locked && (
              <button type="button" className="underline" onClick={() => change({ headline: "" }, "Motif rétabli")}>Rétablir l&apos;original</button>
            )}
          </>
        ) : PROVENANCE[report.headline.source] ?? ""}
      </p>

      <SummaryStatus report={report} />
      <AttentionList items={report.attention} />
    </header>
  );
}

function Allergies({ header }: { header: Report["header"] }) {
  if (header.allergies.length) {
    return (
      <span className="text-destructive">
        <b className="font-semibold">Allergies :</b>{" "}
        {header.allergies.map((a) => a.reaction ? `${a.substance} (${a.reaction})` : a.substance).join(", ")}
      </span>
    );
  }
  return (
    <span className="text-muted-foreground">
      {header.allergies_status === "none" ? "Aucune allergie connue" : "Allergies non renseignées"}
    </span>
  );
}

function SummaryStatus({ report }: { report: Report }) {
  if (report.summary_status === "ready") return null;
  const pending = report.summary_status === "pending";
  return (
    <div role="status" className="mt-4 rounded-card border border-warning/40 bg-warning/10 px-4 py-3 text-[13.5px]">
      <p className="font-semibold text-warn">
        {pending ? "Synthèse française en attente." : "La synthèse générée doit être vérifiée."}
      </p>
      <p className="mt-0.5 text-muted-foreground">
        {pending
          ? "Les réponses sont montrées dans les mots du patient, sans traduction. Rien n'a été complété à leur place."
          : "Elle ne respecte pas entièrement le format attendu. Comparez avec l'entretien avant de signer."}
      </p>
      {report.summary_issues.length > 0 && (
        <details className="mt-1.5 text-[12.5px] text-muted-foreground">
          <summary className="cursor-pointer">Détail ({report.summary_issues.length})</summary>
          <ul className="mt-1 list-disc pl-4">{report.summary_issues.map((i) => <li key={i}>{i}</li>)}</ul>
        </details>
      )}
    </div>
  );
}

const KIND_TONE: Record<Attention["kind"], string> = {
  warning_sign: "text-destructive",
  patient_question: "text-aqua",
  discrepancy: "text-warn",
  to_clarify: "text-warn",
};

function AttentionList({ items }: { items: Attention[] }) {
  const { draft } = useBrief();
  if (!items.length) return null;
  return (
    <section aria-labelledby="todo-title" className="mt-5 rounded-card bg-muted px-4 py-3.5">
      <h2 id="todo-title" className="eyebrow-title mb-2">À voir pendant la consultation</h2>
      <ul className="m-0 list-none p-0">
        {items.map((a, i) => (
          <li key={i} className="grid grid-cols-[160px_minmax(0,1fr)] gap-3 border-t border-border py-2 text-[13.5px] first:border-t-0 max-md:grid-cols-1 max-md:gap-0.5">
            <span className={`font-semibold ${KIND_TONE[a.kind]}`}>{a.title}</span>
            <span>
              <AbbrText text={a.text} choices={draft.abbreviation_choices} />
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
