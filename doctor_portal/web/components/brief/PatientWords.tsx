"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";

interface Interview {
  language: string | null;
  exchanges: { n: number; question: string; answer: string; extracted: { response_status?: string }[] }[];
  waiting_room: { n: number; kind: string; text: string; at: string | null }[];
}

const STATUS: Record<string, string> = { refused: "N'a pas souhaité répondre", skipped: "Question passée" };

/**
 * The patient's answers exactly as written (Darija, Arabizi, French), next to SanoX's questions. Closed by
 * default: the brief is the working document; this is the source, opened on purpose (and logged server-side).
 */
export function PatientWords({ recordId }: { recordId: string }) {
  const [data, setData] = useState<Interview | null>(null);
  const [error, setError] = useState<string | null>(null);

  function load(open: boolean) {
    if (!open || data) return;
    api<Interview>(`/reports/${encodeURIComponent(recordId)}/interview`)
      .then(setData)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Chargement impossible."));
  }

  return (
    <section className="mx-auto -mt-24 max-w-[1360px] px-6 pb-32 max-md:px-3">
      <details className="group border-t border-border pt-5" onToggle={(e) => load((e.target as HTMLDetailsElement).open)}>
        <summary className="flex cursor-pointer list-none items-baseline justify-between gap-4">
          <span>
            <span className="t-section">Réponses d&apos;origine</span>
            <span className="ml-2 text-[13.5px] text-muted-foreground">les mots du patient, sans reformulation</span>
          </span>
          <span className="text-[13.5px] font-medium text-primary group-open:hidden">Afficher</span>
          <span className="hidden text-[13.5px] font-medium text-primary group-open:inline">Masquer</span>
        </summary>

        {error && <p role="alert" className="mt-4 text-[13.5px] text-destructive">{error}</p>}
        {!data && !error && <div className="mt-4 h-24 animate-pulse rounded-card bg-muted/50" aria-busy="true" />}
        {data && (
          <div className="mt-4 grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
            <ol className="m-0 list-none divide-y divide-border p-0">
              {data.exchanges.map((e) => {
                const status = e.extracted[0]?.response_status;
                return (
                  <li key={e.n} className="grid gap-1 py-3 sm:grid-cols-[2.5rem_1fr]">
                    <span className="text-[12.5px] tabular-nums text-muted-foreground">{e.n}</span>
                    <div className="grid gap-1">
                      <p dir="auto" className="text-[13.5px] text-muted-foreground">{e.question}</p>
                      {status && STATUS[status]
                        ? <p className="text-[13.5px] italic text-muted-foreground">{STATUS[status]}</p>
                        : <p dir="auto" className="text-[15px]">{e.answer}</p>}
                    </div>
                  </li>
                );
              })}
            </ol>
            {data.waiting_room.length > 0 && (
              <aside className="h-fit rounded-card border border-border bg-card px-4 py-3">
                <p className="text-[13.5px] font-semibold">Écrit en salle d&apos;attente</p>
                <ul className="mt-2 grid list-none gap-2 p-0">
                  {data.waiting_room.map((m) => <li key={m.n} dir="auto" className="text-[13.5px]">{m.text}</li>)}
                </ul>
              </aside>
            )}
          </div>
        )}
      </details>
    </section>
  );
}
