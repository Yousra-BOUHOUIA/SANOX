import Link from "next/link";
import type { QueueItem } from "@/lib/types";
import { Icon } from "./Icon";

// Markers are words with a dot, never colour alone. A warning sign is shown, not used to reorder the queue.
export function Markers({ item }: { item: QueueItem }) {
  const { flags } = item;
  return (
    <>
      {flags.warning_sign > 0 && <span className="marker font-semibold text-destructive">Signe d&apos;alerte rapporté</span>}
      {item.closing_type === "escalated" && flags.warning_sign === 0 && (
        <span className="marker font-semibold text-destructive">Entretien orienté en urgence</span>
      )}
      {flags.patient_question > 0 && <span className="marker text-aqua">Question du patient</span>}
      {flags.discrepancy > 0 && <span className="marker text-warn">Écart avec le dossier</span>}
      {flags.to_clarify > 0 && <span className="marker text-warn">À clarifier</span>}
      {item.closing_type === "incomplete" && <span className="marker">Entretien incomplet</span>}
      {item.closing_type === "abandoned" && <span className="marker">Entretien interrompu</span>}
      {item.summary_status !== "ready" && <span className="marker text-warn">Synthèse à vérifier</span>}
    </>
  );
}

export function ReviewState({ state }: { state: QueueItem["review_state"] }) {
  if (state === "signed") return <span className="marker text-success">Signé</span>;
  if (state === "seen") return <span className="marker">Lu</span>;
  return <span className="marker text-primary">Non lu</span>;
}

export function PatientLink({ item, lead, trailing }: { item: QueueItem; lead: React.ReactNode; trailing: React.ReactNode }) {
  return (
    <Link href={`/consultations/${encodeURIComponent(item.record_id)}`}
      className="grid grid-cols-[32px_80px_minmax(0,1fr)_auto_16px] items-center gap-4 px-5 py-4 transition-colors hover:bg-muted/50 max-md:grid-cols-[28px_minmax(0,1fr)_auto] max-md:gap-x-3">
      {lead}
      <span className="text-[13px] font-medium tabular-nums tracking-[.02em] text-muted-foreground">{item.ticket}</span>
      <span className="min-w-0 max-md:col-span-full">
        {item.patient_name && (
          <span className="flex items-baseline gap-2">
            <bdi dir="auto" className="truncate text-[15px] font-semibold">{item.patient_name}</bdi>
            {item.age_sex && <span className="shrink-0 text-[13.5px] text-muted-foreground">{item.age_sex}</span>}
          </span>
        )}
        <span className={`block truncate ${item.patient_name ? "text-[13.5px] text-muted-foreground" : "text-[15px]"}`}>{item.headline}</span>
        <span className="mt-1.5 flex flex-wrap gap-x-3.5 gap-y-1 text-[12.5px] text-muted-foreground">
          <Markers item={item} />
        </span>
      </span>
      <span className="whitespace-nowrap text-[12.5px] text-muted-foreground max-md:col-start-3 max-md:row-start-1">{trailing}</span>
      <Icon name="next" className="size-4 text-muted-foreground max-md:hidden" />
    </Link>
  );
}
