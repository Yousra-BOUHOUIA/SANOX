"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import type { QueueItem } from "@/lib/types";
import { PatientLink, ReviewState } from "@/components/PatientRow";
import { Icon } from "@/components/Icon";
import { shortDay } from "@/lib/format";

type Block = { status?: "present" | "none" | "unknown"; items?: Record<string, unknown>[] };
interface PatientFile { patient_id: string; profile: Record<string, unknown>; consultations: QueueItem[] }

// The profile as the patient keeps it today. Each consultation's brief keeps the profile as it was that day.
const SECTIONS: [string, string][] = [
  ["allergies", "Allergies"],
  ["medical_history", "Antécédents"],
  ["previous_diagnoses", "Diagnostics antérieurs"],
  ["medications", "Traitements habituels"],
  ["surgical_history", "Chirurgies"],
  ["hospitalization_history", "Hospitalisations"],
  ["ongoing_follow_up", "Suivi en cours"],
  ["family_history", "Antécédents familiaux"],
  ["lifestyle", "Mode de vie"],
  ["vaccinations", "Vaccinations"],
];
const SEX: Record<string, string> = { female: "Femme", male: "Homme" };
const CYCLE: Record<string, string> = { regular: "régulier", irregular: "irrégulier", absent: "absent", unknown: "non renseigné" };
const PREGNANCY: Record<string, string> = { not_pregnant: "non", suspected: "suspectée", confirmed: "confirmée", unknown: "non renseignée" };
const DELIVERY: Record<string, string> = { vaginal: "voie basse", caesarean: "césarienne", instrumental: "instrumental", unknown: "non précisé" };

function itemText(i: Record<string, unknown>): string {
  if (i.aspect) return `${i.aspect} : ${i.details}`;
  const main = ["substance", "condition", "diagnosis", "name", "procedure", "reason", "vaccine"].map((k) => i[k]).find(Boolean);
  const extra = [i.relative && i.relative !== "Famille proche (non précisé)" ? i.relative : null, i.reaction || null, i.year || null]
    .filter(Boolean);
  return `${main ?? "—"}${extra.length ? ` (${extra.join(", ")})` : ""}`;
}

function femaleLines(fp: Record<string, unknown>): string[] {
  const out = [`Cycle : ${fp.menopause ? "ménopause" : CYCLE[String(fp.cycle)] ?? "non renseigné"}`,
    `Grossesse en cours : ${PREGNANCY[String((fp.pregnancy as { status?: string })?.status)] ?? "non renseignée"}`];
  const n = (v: unknown, one: string) => `${v} ${one}${Number(v) > 1 ? "s" : ""}`;
  const gp = [fp.pregnancies_count != null ? n(fp.pregnancies_count, "grossesse") : null,
    fp.births_count != null ? n(fp.births_count, "naissance") : null,
    fp.miscarriages_count != null ? `${fp.miscarriages_count} fausse(s) couche(s)` : null].filter(Boolean);
  if (gp.length) out.push(gp.join(" · "));
  if (Array.isArray(fp.delivery_modes) && fp.delivery_modes.length)
    out.push(`Accouchement : ${fp.delivery_modes.map((m) => DELIVERY[String(m)] ?? m).join(", ")}`);
  if (fp.contraception) out.push(`Contraception : ${fp.contraception}`);
  return out;
}

export default function PatientFilePage() {
  const { id } = useParams<{ id: string }>();
  const [file, setFile] = useState<PatientFile | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<PatientFile>(`/patients/${encodeURIComponent(id)}`).then(setFile)
      .catch((e) => setError(e instanceof ApiError && e.status === 404 ? "Ce patient ne fait pas partie de vos patients." : String(e)));
  }, [id]);

  if (error) return (
    <main className="mx-auto max-w-[960px] px-8 pt-10">
      <p role="alert" className="panel px-6 py-10 text-center">{error}</p>
      <Link href="/patients" className="mt-4 inline-block text-[13.5px] underline">Retour à mes patients</Link>
    </main>
  );
  if (!file) return <main className="mx-auto max-w-[960px] px-8 pt-10"><div className="panel h-60" aria-busy="true" /></main>;

  const p = file.profile;
  const fp = p.female_profile as Record<string, unknown> | undefined;
  return (
    <main className="mx-auto max-w-[960px] px-8 pt-10 pb-24 max-sm:px-4">
      <Link href="/patients" className="inline-flex items-center gap-1 text-[13px] font-medium text-muted-foreground hover:text-foreground">
        <Icon name="back" className="size-4" />Mes patients
      </Link>
      <header className="mt-3 mb-8 flex items-center gap-4">
        <span aria-hidden="true" className="flex size-14 shrink-0 items-center justify-center rounded-full bg-nav text-[18px] font-semibold text-primary">
          {String(p.full_name ?? "?").split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase()}
        </span>
        <div>
        <h1 className="t-display"><bdi dir="auto">{String(p.full_name ?? "Nom non renseigné")}</bdi></h1>
        <p className="mt-0.5 text-[13.5px] text-muted-foreground">
          {[p.age != null ? `${p.age} ans` : null, p.sex ? SEX[String(p.sex)] : null,
            p.date_of_birth ? `né(e) le ${new Date(String(p.date_of_birth)).toLocaleDateString("fr-FR")}` : null,
            file.patient_id].filter(Boolean).join(" · ")}
        </p>
        </div>
      </header>

      <section aria-labelledby="dossier" className="panel mb-10 overflow-hidden">
        <h2 id="dossier" className="border-b border-border px-5 py-3.5 t-section">Dossier déclaré par le patient</h2>
        <dl className="divide-y divide-border">
          {SECTIONS.filter(([k]) => p[k] !== undefined).map(([k, label]) => {
            const b = p[k] as Block;
            return (
              <div key={k} className="grid grid-cols-[180px_minmax(0,1fr)] gap-4 px-5 py-3 text-[13.5px] max-sm:grid-cols-1 max-sm:gap-0.5">
                <dt className="text-muted-foreground">{label}</dt>
                <dd>
                  {b.status === "present" && b.items?.length
                    ? b.items.map((i, n) => <span key={n} className="block" dir="auto">{itemText(i)}</span>)
                    : <span className="text-muted-foreground">{b.status === "none" ? "Aucun" : "Non renseigné"}</span>}
                </dd>
              </div>
            );
          })}
          {fp && (
            <div className="grid grid-cols-[180px_minmax(0,1fr)] gap-4 px-5 py-3 text-[13.5px] max-sm:grid-cols-1 max-sm:gap-0.5">
              <dt className="text-muted-foreground">Profil gynécologique</dt>
              <dd>{femaleLines(fp).map((l) => <span key={l} className="block">{l}</span>)}</dd>
            </div>
          )}
        </dl>
        <p className="border-t border-border bg-muted/50 px-5 py-3 text-[12.5px] text-muted-foreground">
          Renseigné par le patient, non vérifié. Chaque brief garde le dossier tel qu&apos;il était le jour de la consultation.
        </p>
      </section>

      <h2 className="t-section mb-3">Consultations avec vous</h2>
      {file.consultations.length === 0 ? (
        <p className="panel px-5 py-6 text-[13.5px] text-muted-foreground">Aucune consultation enregistrée.</p>
      ) : (
        <div className="panel divide-y divide-border">
          {file.consultations.map((c) => (
            <PatientLink key={c.record_id} item={c}
              lead={<span className="text-[13.5px] text-muted-foreground tabular-nums">{shortDay(c.arrived_at)}</span>}
              trailing={<ReviewState state={c.review_state} />} />
          ))}
        </div>
      )}
    </main>
  );
}
