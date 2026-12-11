"use client";

import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { dayLabel, time } from "@/lib/format";
import type { QueueItem } from "@/lib/types";
import { Icon } from "@/components/Icon";
import { PatientLink, ReviewState } from "@/components/PatientRow";

// Two separate axes: where the doctor's review stands, and how the interview ended. An incomplete interview is not
// an escalated one, and a completed interview is not a signed brief.
const FILTERS = [
  { key: "all", label: "Toutes" },
  { key: "unseen", label: "Non lues" },
  { key: "to_sign", label: "À signer" },
  { key: "signed", label: "Signées" },
  { key: "escalated", label: "Orientées en urgence" },
  { key: "incomplete", label: "Incomplètes" },
  { key: "abandoned", label: "Interrompues" },
] as const;
type FilterKey = (typeof FILTERS)[number]["key"];

export default function ConsultationsPage() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<FilterKey>("all");

  useEffect(() => {  // the dashboard links here with ?status=…
    const wanted = new URLSearchParams(window.location.search).get("status");
    if (FILTERS.some((f) => f.key === wanted)) setStatus(wanted as FilterKey);
  }, []);
  const [items, setItems] = useState<QueueItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ctl = new AbortController();
    const t = setTimeout(() => {
      const qs = new URLSearchParams({ q, status });
      api<{ items: QueueItem[] }>(`/consultations?${qs}`, { signal: ctl.signal })
        .then((r) => { setItems(r.items); setError(null); })
        .catch((e) => { if (!ctl.signal.aborted) setError(e instanceof ApiError ? e.message : String(e)); });
    }, q ? 250 : 0);
    return () => { clearTimeout(t); ctl.abort(); };
  }, [q, status]);

  const days = useMemo(() => {
    const out: [string, QueueItem[]][] = [];
    for (const item of items ?? []) {
      const label = dayLabel(item.arrived_at);
      const last = out[out.length - 1];
      if (last && last[0] === label) last[1].push(item);
      else out.push([label, [item]]);
    }
    return out;
  }, [items]);

  return (
    <main className="mx-auto max-w-[960px] px-8 pt-10 pb-24 max-sm:px-4">
      <h1 className="t-display mb-6">Consultations</h1>

      <div className="mb-3.5 flex flex-wrap gap-2.5">
        <label className="relative min-w-60 flex-1">
          <span className="sr-only">Rechercher</span>
          <Icon name="search" className="pointer-events-none absolute top-3 left-3 size-4 text-muted-foreground" />
          <input className="input pl-9" type="search" placeholder="Nom, n° patient, ticket ou motif" value={q}
            onChange={(e) => setQ(e.target.value)} />
        </label>
        <div className="flex flex-wrap gap-0.5 rounded-control bg-muted p-1" role="group" aria-label="Filtrer">
          {FILTERS.map((f) => (
            <button key={f.key} type="button" aria-pressed={status === f.key} onClick={() => {
              setStatus(f.key);
              window.history.replaceState(null, "", f.key === "all" ? "/consultations" : `/consultations?status=${f.key}`);
            }}
              className={`h-8 rounded-lg px-3 text-[13px] font-medium transition-colors ${
                status === f.key ? "bg-card text-foreground shadow-[var(--e1)]" : "text-muted-foreground hover:text-foreground"}`}>
              {f.label}
            </button>
          ))}
        </div>
      </div>

      {error && <p role="alert" className="mb-4 text-[13.5px] text-destructive">{error}</p>}

      {!items ? (
        <div className="panel h-40" aria-busy="true" />
      ) : items.length === 0 ? (
        <p className="panel px-6 py-10 text-center text-[13.5px] text-muted-foreground">
          {q ? `Aucune consultation ne correspond à « ${q} ».` : "Aucune consultation dans cette liste."}
        </p>
      ) : (
        days.map(([label, rows]) => (
          <section key={label} aria-label={label}>
            <h2 className="eyebrow-title mx-1 mt-7 mb-2.5">{label}</h2>
            <ul className="panel divide-y divide-border overflow-hidden">
              {rows.map((item) => (
                <li key={item.record_id}>
                  <PatientLink item={item}
                    lead={<span className="text-[13.5px] text-muted-foreground tabular-nums">{time(item.arrived_at)}</span>}
                    trailing={<ReviewState state={item.review_state} />} />
                </li>
              ))}
            </ul>
          </section>
        ))
      )}
    </main>
  );
}
