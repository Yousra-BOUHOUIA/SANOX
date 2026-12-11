import Link from "next/link";
import { d } from "@/lib/i18n";
import { Chevron } from "./Shell";
import type { VisitRow } from "@/lib/types";

export function visitDay(iso: string) {
  return new Date(iso).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
}

/** Where a visit stands, in the patient's words. The doctor's review is a second line, never merged into it. */
const DOT: Record<string, string> = {
  not_started: "bg-ink-3", in_progress: "bg-primary", completed: "bg-success",
  incomplete: "bg-warning-strong", escalated: "bg-destructive", abandoned: "bg-ink-3",
};

export function VisitState({ v }: { v: VisitRow }) {
  const closed = v.status !== "not_started" && v.status !== "in_progress";
  return (
    <span className="grid gap-1 text-[13px]">
      <span className={`flex items-center gap-2 font-medium ${v.status === "escalated" ? "text-destructive" : "text-foreground"}`}>
        <span aria-hidden="true" className={`size-1.5 shrink-0 rounded-full ${DOT[v.status] ?? "bg-ink-3"}`} />
        {d.visitStatus[v.status]}
      </span>
      {closed && (
        <span className={`ps-3.5 text-[12.5px] ${v.review === "validated" ? "text-success" : "text-muted-foreground"}`}>
          {v.called ? d.calledIn : d.reviewStatus[v.review]}
        </span>
      )}
    </span>
  );
}

export function VisitList({ visits }: { visits: VisitRow[] }) {
  if (!visits.length) return <p className="t-note mt-2">{d.noVisits}</p>;
  return (
    <ul className="card mt-3 divide-y divide-border overflow-hidden">
      {visits.map((v) => (
        <li key={v.id}>
          <Link href={`/mes-visites/${encodeURIComponent(v.id)}`}
            className="flex min-h-16 items-center justify-between gap-3 px-4 py-3.5 transition-colors hover:bg-[#fcfbfd]">
            <span className="grid gap-1">
              <span className="text-[12.5px] text-muted-foreground">
                <bdi dir="ltr">{visitDay(v.date)}</bdi> · <bdi dir="ltr">{v.doctor ?? "—"}</bdi>
              </span>
              <VisitState v={v} />
            </span>
            <Chevron />
          </Link>
        </li>
      ))}
    </ul>
  );
}
