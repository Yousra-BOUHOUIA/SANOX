"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { shortDay } from "@/lib/format";
import { Icon } from "@/components/Icon";

interface PatientItem {
  patient_id: string;
  full_name: string | null;
  age: number | null;
  sex: string | null;
  consultations: number;
  last_at: string | null;
}

const SEX: Record<string, string> = { female: "Femme", male: "Homme" };

/** The patients linked to this doctor. The server decides who is listed; nothing is filtered here. */
export default function PatientsPage() {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<PatientItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ctl = new AbortController();
    const t = setTimeout(() => {
      api<{ items: PatientItem[] }>(`/patients?${new URLSearchParams({ q })}`, { signal: ctl.signal })
        .then((r) => { setItems(r.items); setError(null); })
        .catch((e) => { if (!ctl.signal.aborted) setError(e instanceof ApiError ? e.message : String(e)); });
    }, q ? 250 : 0);
    return () => { clearTimeout(t); ctl.abort(); };
  }, [q]);

  return (
    <main className="mx-auto max-w-[960px] px-8 pt-10 pb-24 max-sm:px-4">
      <h1 className="t-display mb-6">Mes patients</h1>
      <label className="relative mb-3.5 block">
        <span className="sr-only">Rechercher un patient</span>
        <Icon name="search" className="pointer-events-none absolute top-3 left-3 size-4 text-muted-foreground" />
        <input className="input pl-9" type="search" placeholder="Nom ou n° patient" value={q} onChange={(e) => setQ(e.target.value)} />
      </label>
      {error && <p role="alert" className="mb-4 text-[13.5px] text-destructive">{error}</p>}
      {!items ? (
        <div className="panel h-40" aria-busy="true" />
      ) : items.length === 0 ? (
        <div className="panel px-6 py-10 text-center">
          <p className="t-section">{q ? "Aucun patient ne correspond." : "Aucun patient pour le moment."}</p>
          {!q && <p className="mt-1 text-[13.5px] text-muted-foreground">Un patient apparaît ici dès qu&apos;une consultation vous est attribuée.</p>}
        </div>
      ) : (
        <ul className="panel divide-y divide-border overflow-hidden">
          {items.map((p) => (
            <li key={p.patient_id}>
              <Link href={`/patients/${encodeURIComponent(p.patient_id)}`}
                className="grid grid-cols-[40px_minmax(0,1fr)_auto_16px] items-center gap-4 px-5 py-3.5 transition-colors hover:bg-muted/50">
                <span aria-hidden="true" className="flex size-10 items-center justify-center rounded-full bg-nav text-[13px] font-semibold text-primary">
                  {(p.full_name ?? "?").split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase()}
                </span>
                <span className="min-w-0">
                  <bdi dir="auto" className="block truncate text-[15px] font-semibold">{p.full_name ?? "Nom non renseigné"}</bdi>
                  <span className="text-[12.5px] text-muted-foreground">
                    {[p.age != null ? `${p.age} ans` : null, p.sex ? SEX[p.sex] : null, p.patient_id].filter(Boolean).join(" · ")}
                  </span>
                </span>
                <span className="text-right text-[12.5px] text-muted-foreground">
                  {p.consultations} consultation{p.consultations > 1 ? "s" : ""}
                  {p.last_at && <span className="block">dernière le {shortDay(p.last_at)}</span>}
                </span>
                <Icon name="next" className="size-4 text-muted-foreground" />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
