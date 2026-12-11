"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Preferences, SectionId } from "@/lib/types";
import { useDoctor } from "@/components/DoctorContext";
import { Icon } from "@/components/Icon";

const TITLES: Record<SectionId, string> = {
  reported: "Signes rapportés par le patient",
  chronology: "Chronologie",
  record: "Dossier du patient",
  coverage: "Couverture de l'entretien",
  note: "Note du médecin",
};
const DEFAULT: SectionId[] = ["record", "reported", "chronology", "coverage", "note"];

export default function ProfilePage() {
  const { me, setMe } = useDoctor();
  const prefs = me.preferences ?? {};
  const [order, setOrder] = useState<SectionId[]>(() => {
    const saved = (prefs.section_order ?? []).filter((s) => DEFAULT.includes(s));
    return [...saved, ...DEFAULT.filter((s) => !saved.includes(s))];
  });
  const [status, setStatus] = useState<string | null>(null);

  const move = (i: number, j: number) => {
    const next = [...order];
    [next[i], next[j]] = [next[j], next[i]];
    setOrder(next);
    setStatus(null);
  };

  async function save(e: React.FormEvent) {
    e.preventDefault();
    try {
      const body: Preferences = { section_order: order };
      const saved = await api<Preferences>("/me/preferences", { method: "PUT", json: body });
      setMe({ ...me, preferences: saved });
      setStatus("Préférences enregistrées.");
    } catch (err) {
      setStatus(err instanceof ApiError ? err.message : "Enregistrement impossible.");
    }
  }

  return (
    <main className="mx-auto max-w-[760px] px-8 pt-10 pb-24 max-sm:px-4">
      <h1 className="t-display">Profil</h1>

      <dl className="panel mt-5 grid grid-cols-[160px_minmax(0,1fr)] gap-x-4 px-6 py-2 text-[13.5px] max-sm:grid-cols-1 [&>*]:py-2.5">
        <dt className="text-muted-foreground">Nom</dt><dd className="m-0 font-semibold">{me.name}</dd>
        <dt className="text-muted-foreground">Spécialité</dt><dd className="m-0"><span className="tag">{me.specialty_label}</span></dd>
        <dt className="text-muted-foreground">E-mail</dt><dd className="m-0">{me.email}</dd>
      </dl>
      <p className="mx-1 mt-2 text-[13.5px] text-muted-foreground">
        Votre spécialité détermine les patients que vous voyez et l&apos;organisation de leurs briefs. Pour la changer, contactez la clinique.
      </p>

      <form onSubmit={save} className="mt-8">
        <h2 className="t-section">Ordre des sections du brief</h2>
        <p className="mt-0.5 mb-3 text-[13.5px] text-muted-foreground">
          Appliqué à tous vos nouveaux briefs. Vous pouvez toujours réordonner un brief en particulier.
        </p>
        <ol className="panel m-0 list-none divide-y divide-border p-0">
          {order.map((id, i) => (
            <li key={id} className="flex items-center gap-3 px-4 py-2">
              <span className="grid size-[22px] place-items-center rounded-full bg-primary text-[12.5px] font-semibold text-primary-foreground">{i + 1}</span>
              <span className="flex-1 text-[13.5px]">{TITLES[id]}</span>
              <button type="button" className="btn-quiet h-8 px-2" disabled={i === 0} onClick={() => move(i, i - 1)} aria-label={`Monter ${TITLES[id]}`}>
                <Icon name="up" />
              </button>
              <button type="button" className="btn-quiet h-8 px-2" disabled={i === order.length - 1} onClick={() => move(i, i + 1)} aria-label={`Descendre ${TITLES[id]}`}>
                <Icon name="down" />
              </button>
            </li>
          ))}
        </ol>
        <button type="button" className="btn-quiet mt-2" onClick={() => { setOrder(DEFAULT); setStatus(null); }}>
          Revenir à l&apos;ordre SanoX
        </button>


        <div className="mt-5 flex items-center gap-4">
          <button type="submit" className="btn btn-primary">Enregistrer</button>
          {status && <p role="status" className="text-[13.5px] text-muted-foreground">{status}</p>}
        </div>
      </form>
    </main>
  );
}
