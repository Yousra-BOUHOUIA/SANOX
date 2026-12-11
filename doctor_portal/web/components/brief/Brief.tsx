"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { shortDay, time } from "@/lib/format";
import type { ReportResponse, ReviewData, SectionId } from "@/lib/types";
import { useReview, type SaveState } from "@/lib/useReview";
import { Icon } from "../Icon";
import { Abbreviations, useAbbreviations } from "./Abbreviations";
import { BriefContext, useBrief } from "./BriefContext";
import { Outline } from "./Outline";
import { SectionBody } from "./Sections";
import { SheetHead } from "./SheetHead";

const ALL: SectionId[] = ["record", "reported", "chronology", "coverage", "note"];

function completeOrder(order?: SectionId[] | null): SectionId[] {
  const known = (order ?? []).filter((s) => ALL.includes(s));
  return [...known, ...ALL.filter((s) => !known.includes(s))];
}

/** The live, editable brief. */
export function Brief({ data, onSigned }: { data: ReportResponse; onSigned?: () => void }) {
  const review = useReview(data.report.record_id, data.review);
  const locked = review.state === "signed";
  const signedVersion = review.version;
  useEffect(() => {
    if (signedVersion !== data.review.version) onSigned?.();
  }, [signedVersion]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <BriefFrame data={data} draft={review.draft} locked={locked} change={review.change}
      actions={<ActionBar review={review} data={data} />} toast={review.toast} onToastClose={() => review.setToast(null)}
      blocked={review.blocked.map((a) => a.abbreviation)} />
  );
}

/** A signed version, read-only: the doctor's edits are shown as edits over the generated text. */
export function SignedVersion({ data, snapshot }: {
  data: ReportResponse;
  snapshot: { version: number; signed_at: string; signed_by: string; report: ReportResponse["report"] & Record<string, unknown> };
}) {
  const { report, draft } = useMemo(() => fromSnapshot(snapshot.report), [snapshot]);
  return (
    <BriefFrame data={{ ...data, report }} draft={draft} locked change={() => undefined} blocked={[]}
      banner={
        <p className="mb-4 rounded-card bg-accent px-4 py-2.5 text-[13.5px] text-aqua">
          Version {snapshot.version} signée par {snapshot.signed_by} le {shortDay(snapshot.signed_at)} à {time(snapshot.signed_at)}.
          {" "}<Link className="font-semibold underline" href={`/consultations/${encodeURIComponent(report.record_id)}`}>Revenir au brief actuel</Link>
        </p>
      } />
  );
}

function fromSnapshot(snap: Record<string, unknown>) {
  const report = structuredClone(snap) as unknown as ReportResponse["report"] & {
    exam_items?: string[]; doctor_note?: string; abbreviation_choices?: Record<string, string>; headline: { text: string; source: string; generated?: string };
  };
  const edits: Record<string, string> = {};
  for (const s of report.sections) {
    const facts = s.kind === "facts" ? s.facts : s.kind === "groups" ? s.groups.flatMap((g) => g.facts) : [];
    for (const f of facts as (typeof facts[number] & { edited?: boolean; generated?: string | null })[]) {
      if (f.edited) { edits[f.id] = f.summary ?? ""; f.summary = f.generated ?? null; }
    }
  }
  const draft: ReviewData = {
    edits, section_order: report.section_order, note: report.doctor_note ?? "",
    exam_items: report.exam_items ?? [], abbreviation_choices: report.abbreviation_choices ?? {},
  };
  if (report.headline.source === "doctor" && report.headline.generated) {
    draft.headline = report.headline.text;
    report.headline = { text: report.headline.generated, source: "composed" };
  }
  return { report, draft };
}

function BriefFrame({
  data, draft, locked, change, actions, toast, onToastClose, blocked, banner,
}: {
  data: ReportResponse;
  draft: ReviewData;
  locked: boolean;
  change: (patch: ReviewData, undo?: string) => void;
  actions?: React.ReactNode;
  toast?: { id: number; text: string; undo?: () => void } | null;
  onToastClose?: () => void;
  blocked: string[];
  banner?: React.ReactNode;
}) {
  const { report } = data;
  const [current, setCurrent] = useState<SectionId | null>(null);
  const [seen, setSeen] = useState<Set<SectionId>>(new Set());
  const sheet = useRef<HTMLDivElement>(null);

  const order = completeOrder(draft.section_order ?? data.preferences.section_order ?? report.section_order);
  const sections = useMemo(() => new Map(report.sections.map((s) => [s.id, s])), [report.sections]);
  const titles = Object.fromEntries(report.sections.map((s) => [s.id, s.title]));

  // A section counts as read once most of it has been on screen.
  useEffect(() => {
    const root = sheet.current;
    if (!root) return;
    const io = new IntersectionObserver((entries) => {
      for (const e of entries) {
        const id = e.target.getAttribute("data-section") as SectionId;
        if (e.isIntersecting) {
          setCurrent(id);
          if (e.intersectionRatio > 0.6 || e.boundingClientRect.height < window.innerHeight * 0.5) {
            setSeen((s) => (s.has(id) ? s : new Set(s).add(id)));
          }
        }
      }
    }, { rootMargin: "-80px 0px -45% 0px", threshold: [0, 0.6] });
    root.querySelectorAll("[data-section]").forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, [order.join()]);

  const move = (from: number, to: number) => {
    const next = [...order];
    const [item] = next.splice(from, 1);
    next.splice(to, 0, item);
    change({ section_order: next }, "Ordre des sections modifié");
  };

  const ctx = { report, draft, locked, change };

  return (
    <BriefContext.Provider value={ctx}>
      <main className="mx-auto max-w-[1360px] px-8 pt-8 pb-32 max-md:px-4">
        <div className="mb-5 flex items-center gap-3 text-[13.5px]">
          <Link href="/" className="btn-quiet pl-1.5"><Icon name="back" /> Patients</Link>
          <span className="flex-1" />
          {data.versions.length > 0 && (
            <span className="text-[13.5px] text-muted-foreground max-md:hidden">
              Signé :{" "}
              {data.versions.map((v, i) => (
                <span key={v.version}>
                  {i > 0 && ", "}
                  <Link className="underline-offset-2 hover:text-primary hover:underline" href={`?v=${v.version}`}
                    title={`Signée par ${v.signed_by} le ${shortDay(v.signed_at)} à ${time(v.signed_at)}`}>v{v.version}</Link>
                </span>
              ))}
            </span>
          )}
          <ExportPdf recordId={report.record_id} ticket={data.ticket} />
        </div>
        {banner}
        <div className="grid grid-cols-[200px_minmax(0,760px)] items-start gap-8 max-xl:grid-cols-[180px_minmax(0,1fr)] max-lg:grid-cols-1">
          <Outline order={order} titles={titles} current={current} seen={seen} locked={locked} onMove={move} />
          <div ref={sheet} className="panel min-w-0">
            <SheetHead ticket={data.ticket} arrivedAt={data.arrived_at} />
            {order.map((id, i) => {
              const s = sections.get(id);
              if (!s) return null;
              return (
                <section key={id} id={`sec-${id}`} data-section={id} aria-labelledby={`t-${id}`}
                  className="scroll-mt-20 border-t border-border px-7 pt-5.5 pb-5 first-of-type:border-t-0 max-md:px-5">
                  <h2 id={`t-${id}`} className="t-section mb-3 flex items-center gap-2.5">
                    <span className="grid size-[22px] flex-none place-items-center rounded-full bg-primary text-[12.5px] font-semibold text-primary-foreground">{i + 1}</span>
                    {s.title}
                  </h2>
                  <SectionBody section={s} />
                </section>
              );
            })}
            <AbbreviationsPanel blocked={blocked} />
          </div>
        </div>
      </main>
      {actions}
      {toast && (
        <div role="status" key={toast.id}
          className="fixed bottom-[84px] left-1/2 z-40 flex -translate-x-1/2 items-center gap-3.5 rounded-card bg-foreground py-2.5 pr-3 pl-4 text-[13.5px] text-background shadow-lift">
          {toast.text}
          {toast.undo && (
            <button type="button" className="inline-flex items-center gap-1 font-semibold text-primary-inverse"
              onClick={() => { toast.undo!(); onToastClose?.(); }}>
              <Icon name="undo" className="size-3.5" /> Annuler
            </button>
          )}
        </div>
      )}
    </BriefContext.Provider>
  );
}

function AbbreviationsPanel({ blocked }: { blocked: string[] }) {
  const entries = useAbbreviations();
  return <Abbreviations entries={entries} highlight={blocked} />;
}

function ActionBar({ review, data }: { review: ReturnType<typeof useReview>; data: ReportResponse }) {
  const { state, version, saveState } = review;
  const [busy, setBusy] = useState(false);

  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    try { await fn(); } finally { setBusy(false); }
  }

  async function sign() {
    setBusy(true);
    const ok = await review.sign();
    setBusy(false);
    if (!ok) document.getElementById("sec-abbreviations")?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  return (
    <div className="fixed bottom-4 left-1/2 z-30 flex w-[min(760px,calc(100%-32px))] -translate-x-1/2 items-center gap-3 rounded-card border border-border bg-card py-2.5 pr-2.5 pl-4.5 shadow-lift">
      <p className="m-0 min-w-0 flex-1 text-[13.5px] text-muted-foreground" aria-live="polite">
        <StatusLine state={state} version={version} saveState={saveState} versions={data.versions.length} blocked={review.blocked.length} />
      </p>
      {state === "new" && (
        <button type="button" className="btn" disabled={busy} onClick={() => run(review.markSeen)}>Marquer comme lu</button>
      )}
      {state === "signed" ? (
        <button type="button" className="btn" disabled={busy} onClick={() => run(review.reopen)}>Rouvrir pour corriger</button>
      ) : (
        <button type="button" className="btn btn-primary" disabled={busy || saveState === "conflict"} onClick={sign}>
          {busy ? "Signature…" : "Signer le brief"}
        </button>
      )}
    </div>
  );
}

function StatusLine({ state, version, saveState, versions, blocked }: {
  state: string; version: number; saveState: SaveState; versions: number; blocked: number;
}) {
  if (saveState === "conflict") {
    return <span className="text-destructive">Le brief a été modifié ailleurs. <button type="button" className="underline" onClick={() => location.reload()}>Recharger</button></span>;
  }
  if (saveState === "error") return <span className="text-destructive">Enregistrement impossible, nouvel essai à la prochaine modification.</span>;
  if (blocked) return <span className="text-warn">Précisez {blocked > 1 ? `${blocked} abréviations` : "une abréviation"} avant de signer.</span>;
  if (state === "signed") return <span className="font-semibold text-success">Signé · version {version}</span>;
  const saving = saveState === "saving" ? "Enregistrement…" : "Modifications enregistrées";
  return (
    <>
      {state === "new" ? "Non lu" : saving}
      {versions > 0 && ` · ${versions} version${versions > 1 ? "s" : ""} signée${versions > 1 ? "s" : ""} avant`}
    </>
  );
}

export { useBrief };

/** Downloads the LaTeX-made PDF; the server says plainly when it cannot produce one. */
function ExportPdf({ recordId, ticket }: { recordId: string; ticket: string }) {
  const [state, setState] = useState<"idle" | "busy" | string>("idle");

  async function download() {
    setState("busy");
    try {
      const res = await fetch(`/api/reports/${encodeURIComponent(recordId)}/export.pdf`, { credentials: "same-origin" });
      if (!res.ok) {
        const detail = await res.json().then((b) => b.detail).catch(() => null);
        setState(typeof detail === "string" ? detail : "Export impossible pour le moment.");
        return;
      }
      const url = URL.createObjectURL(await res.blob());
      const a = Object.assign(document.createElement("a"), { href: url, download: `brief-${ticket}.pdf` });
      a.click();
      URL.revokeObjectURL(url);
      setState("idle");
    } catch {
      setState("Export impossible : le serveur ne répond pas.");
    }
  }

  return (
    <span className="flex items-center gap-2">
      {state !== "idle" && state !== "busy" && <span role="alert" className="max-w-80 text-[12.5px] text-destructive">{state}</span>}
      <button type="button" className="btn-quiet" onClick={download} disabled={state === "busy"}>
        <Icon name="download" /> {state === "busy" ? "Préparation du PDF…" : "Exporter en PDF"}
      </button>
    </span>
  );
}
