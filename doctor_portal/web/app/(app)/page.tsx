"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { plural, todayLong, waited } from "@/lib/format";
import type { QueueItem } from "@/lib/types";
import { useDoctor } from "@/components/DoctorContext";
import { Icon } from "@/components/Icon";
import { Overview } from "@/components/Overview";
import { PatientLink, ReviewState } from "@/components/PatientRow";

interface Queue {
  items: QueueItem[];
  waiting: number;
  called: QueueItem | null;
}

export default function TodayPage() {
  const { me } = useDoctor();
  const router = useRouter();
  const [queue, setQueue] = useState<Queue | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [calling, setCalling] = useState(false);

  const load = useCallback(() => {
    api<Queue>("/queue").then(setQueue).catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, []);

  useEffect(() => {
    load();
    const id = setInterval(load, 30_000); // new interviews arrive while the doctor works
    return () => clearInterval(id);
  }, [load]);

  async function callNext() {
    setCalling(true);
    try {
      const next = await api<{ record_id: string }>("/queue/call-next", { method: "POST" });
      router.push(`/consultations/${encodeURIComponent(next.record_id)}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
      setCalling(false);
      load();
    }
  }

  const waiting = queue?.items.filter((i) => i.queue_state === "waiting") ?? [];

  return (
    <main className="mx-auto max-w-[960px] px-8 pt-10 pb-24 max-sm:px-4">
      <div className="mb-7 flex flex-wrap items-end gap-4">
        <div>
          <p className="eyebrow-title">{todayLong()} · {me.specialty_label}</p>
          <h1 className="t-display mt-1.5">Aujourd&apos;hui</h1>
        </div>
        <button type="button" onClick={callNext} disabled={calling || !waiting.length} className="btn btn-primary ml-auto px-5">
          <Icon name="bell" className="size-4" />
          {calling ? "Appel…" : waiting.length ? <>Appeler le suivant <span className="opacity-70">· {waiting[0].ticket}</span></> : "Aucun patient à appeler"}
        </button>
      </div>

      <Overview />

      {queue?.called && (
        <section aria-label="Patient appelé" className="panel mb-8 border-primary/25">
          <p className="px-5 pt-4 eyebrow-title">Dans votre cabinet</p>
          <PatientLink item={queue.called}
            lead={<span className="grid size-7 place-items-center rounded-lg bg-primary text-primary-foreground"><Icon name="bell" className="size-3.5" /></span>}
            trailing={<ReviewState state={queue.called.review_state} />} />
        </section>
      )}

      <div className="mb-3 flex items-baseline justify-between gap-4">
        <h2 className="t-section">Salle d&apos;attente</h2>
        {queue && <span className="text-[13px] text-muted-foreground">{plural(queue.waiting, "patient")} en attente</span>}
      </div>

      {error && <p role="alert" className="mb-4 text-[13.5px] text-destructive">{error}</p>}

      {!queue ? (
        <div className="panel h-40" aria-busy="true" />
      ) : waiting.length === 0 ? (
        <div className="panel px-6 py-12 text-center">
          <p className="t-section">Personne n&apos;attend pour le moment.</p>
          <p className="mt-1 text-[13.5px] text-muted-foreground">
            Les patients apparaissent ici dès qu&apos;ils ont terminé leur entretien avec SanoX.
          </p>
        </div>
      ) : (
        <ol className="panel divide-y divide-border overflow-hidden">
          {waiting.map((item, i) => (
            <li key={item.record_id}>
              <PatientLink item={item}
                lead={<span className="grid size-7 place-items-center rounded-lg bg-muted text-[12.5px] font-semibold tabular-nums text-muted-foreground">{i + 1}</span>}
                trailing={<>attend depuis {waited(item.wait_minutes)}</>} />
            </li>
          ))}
        </ol>
      )}

      <p className="mx-1 mt-3 text-[12.5px] text-muted-foreground">
        Les patients ayant rapporté un signe d&apos;alerte passent en tête, puis l&apos;ordre d&apos;arrivée.
      </p>
    </main>
  );
}
