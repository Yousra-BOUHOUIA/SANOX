"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { d } from "@/lib/i18n";
import type { Account, Clinic, VisitRow } from "@/lib/types";
import { Chevron, EmergencyLine, FeatureIcon, HeaderButton, Screen, Shell, Spinner, Title } from "@/components/Shell";
import { VisitList, VisitState } from "@/components/Visits";

/** A signed-in patient's home: today's visit and what to do next, their profile, a doctor to see, past visits. */
export default function Visit() {
  const router = useRouter();
  const [acc, setAcc] = useState<Account | null>(null);
  const [clinic, setClinic] = useState<Clinic | null>(null);
  const [visits, setVisits] = useState<VisitRow[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Account>("/account").then(setAcc).catch((e) => { if ((e as ApiError).status === 401) router.replace("/"); });
    api<Clinic>("/clinic").then(setClinic).catch(() => setError(d.offline));
    api<{ items: VisitRow[] }>("/account/consultations").then((r) => setVisits(r.items)).catch(() => setVisits([]));
  }, [router]);

  async function start(doctorId: string) {
    setBusy(doctorId);
    setError(null);
    try {
      await api("/account/visit", { doctor_id: doctorId });
      router.push("/consultation");
    } catch (e) {
      const err = e as ApiError;
      if (err.status === 401) return router.replace("/");
      setError(err.status === 0 ? d.offline : err.message || d.genericError);
      setBusy(null);
    }
  }

  async function logout() {
    await api("/account/logout", {}).catch(() => undefined);
    router.replace("/");
  }

  if (!acc || !clinic || !visits) return <Shell><Spinner label={d.loading} /></Shell>;

  const mine = new Set(acc.my_doctors ?? []);
  const doctors = [...clinic.doctors].sort((a, b) => Number(mine.has(b.id)) - Number(mine.has(a.id)));
  const missing = acc.steps.filter((s) => !s.answered).length;
  const today = new Date().toISOString().slice(0, 10);
  const current = visits.find((v) => v.date.slice(0, 10) === today && (v.resumable || !v.called));
  const past = visits.filter((v) => v !== current);

  return (
    <Shell aside={<HeaderButton icon="logout" label={d.logout} onClick={logout} />}>
      <Screen actions={<EmergencyLine d={d} />}>
        <Title size="display">{d.helloName(acc.first_name)}</Title>

        {current && (
          <section aria-labelledby="today" className="card mt-6 overflow-hidden">
            <div className="flex items-center gap-3 px-4 pt-4">
              <span className="avatar">{initials(current.doctor ?? "")}</span>
              <div className="min-w-0 flex-1">
                <p id="today" className="text-[12px] font-medium text-primary">{d.todayVisit}</p>
                <p className="truncate text-[15px] font-semibold"><bdi dir="ltr">{current.doctor}</bdi></p>
                <p className="text-[12.5px] text-muted-foreground"><bdi dir="ltr">{current.specialty}</bdi></p>
              </div>
            </div>
            <div className="mx-4 mt-4 border-t border-border pt-3"><VisitState v={current} /></div>
            <div className="p-4 pt-3">
              {current.resumable && current.doctor_id ? (
                <button type="button" className="btn btn-primary" disabled={!!busy} onClick={() => start(current.doctor_id!)}>
                  {busy ? <span className="spinner" aria-label={d.loading} /> : current.status === "in_progress" ? d.continueVisit : d.startVisit}
                </button>
              ) : (
                <Link href={`/mes-visites/${encodeURIComponent(current.id)}`} className="btn">{d.seeVisit}</Link>
              )}
            </div>
          </section>
        )}

        <Link href="/dossier" className="card mt-3 flex items-center gap-3.5 px-4 py-3.5 transition-colors hover:border-border-strong">
          <FeatureIcon name="file" />
          <span className="grid min-w-0 flex-1 gap-0.5">
            <span className="text-[15px] font-medium">{d.profileTitle}</span>
            <span className={`text-[12.5px] ${missing ? "text-warning-strong" : "text-muted-foreground"}`}>
              {missing ? d.profileMissing(missing) : d.profileComplete}
            </span>
          </span>
          <Chevron />
        </Link>

        <h2 className="t-section mt-9">{current ? d.newVisitTitle : d.whichDoctor}</h2>
        {doctors.length === 0 && <p className="t-note mt-2">{d.noDoctors}</p>}
        <ul className="card mt-3 divide-y divide-border overflow-hidden">
          {doctors.map((doc) => (
            <li key={doc.id}>
              <button type="button" disabled={!!busy} onClick={() => start(doc.id)}
                className="flex min-h-[68px] w-full items-center gap-3 px-4 py-3 text-start transition-colors hover:bg-[#fcfbfd] disabled:opacity-60">
                <span className="avatar">{initials(doc.name)}</span>
                <span className="grid min-w-0 flex-1 gap-0.5">
                  <bdi dir="ltr" className="truncate text-start text-[15px] font-medium">{doc.name}</bdi>
                  <bdi dir="ltr" className="text-start text-[12.5px] text-muted-foreground">{doc.specialty_label}</bdi>
                </span>
                {mine.has(doc.id) && <span className="rounded-[6px] bg-primary-soft px-2 py-0.5 text-[11.5px] font-medium text-primary">{d.yourDoctor}</span>}
                {busy === doc.id ? <span className="spinner text-primary" aria-label={d.loading} /> : <Chevron />}
              </button>
            </li>
          ))}
        </ul>
        {error && <p role="alert" className="t-note mt-3 !text-destructive">{error}</p>}

        <h2 className="t-section mt-9">{d.myVisits}</h2>
        <VisitList visits={past} />
      </Screen>
    </Shell>
  );
}

function initials(name: string) {
  return name.replace(/^Dr\.?\s+/i, "").split(/\s+/).filter(Boolean).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
}
