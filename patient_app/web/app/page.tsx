"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { d } from "@/lib/i18n";
import type { Account, Clinic } from "@/lib/types";
import { EmergencyLine, FeatureIcon, Screen, Shell, Spinner, Swan, Title } from "@/components/Shell";

type Remembered = { first_name: string; phone_end: string } | null;

/**
 * Where the clinic's QR code leads. A signed-in patient goes straight on; a phone that knows its patient offers one
 * tap to continue; anyone else chooses between creating their medical file and signing in with their phone number.
 */
export default function Entry() {
  const router = useRouter();
  const [clinic, setClinic] = useState<Clinic | null>(null);
  const [known, setKnown] = useState<Remembered | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Clinic>("/clinic").then(setClinic).catch(() => undefined);
    api<Account>("/account")
      .then(() => router.replace("/visite"))
      .catch(() => api<{ patient: Remembered }>("/account/remembered").then((r) => setKnown(r.patient)).catch(() => setKnown(null)));
  }, [router]);

  async function signIn() {
    setBusy(true);
    setError(null);
    try {
      await api("/account/login", {});
      router.replace("/visite");
    } catch (e) {
      const err = e as ApiError;
      setError(err.status === 0 ? d.offline : err.message || d.genericError);
    } finally {
      setBusy(false);
    }
  }

  async function notMe() {
    await api("/account/logout?forget=true", {}).catch(() => undefined);
    setKnown(null);
  }

  if (known === undefined) return <Shell><Spinner label={d.loading} /></Shell>;

  return (
    <Shell aside={clinic?.name && <bdi dir="auto">{clinic.name}</bdi>}>
      {known ? (
        <Screen actions={<>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={signIn}>{d.continueAs(known.first_name)}</button>
            <button type="button" className="btn" onClick={notMe}>{d.notMe}</button>
          </>}>
          <Mark text={d.beforeVisit} />
          <Title size="display">{d.helloName(known.first_name)}</Title>
          <p className="t-lead mt-3">{d.welcomeBackBody}</p>
          {error && <p role="alert" className="t-note mt-5 text-destructive">{error}</p>}
        </Screen>
      ) : (
        <Screen actions={<>
          <Link href="/inscription" className="btn btn-primary">{d.firstVisit}</Link>
          <Link href="/connexion" className="btn">{d.haveAccount}</Link>
          <div className="pt-1"><EmergencyLine d={d} /></div>
        </>}>
          <Mark text={d.beforeVisit} />
          <Title size="display">{d.welcomeTitle}</Title>
          <p className="t-lead mt-3">{d.welcomeBody}</p>
          <ul className="mt-8 grid gap-5">
            {d.welcomeFeatures.map((f) => (
              <li key={f.title} className="flex items-start gap-3.5">
                <FeatureIcon name={f.icon as "choose" | "doctor" | "shield"} />
                <div className="grid gap-0.5 pt-0.5">
                  <p className="t-label">{f.title}</p>
                  <p className="t-note">{f.body}</p>
                </div>
              </li>
            ))}
          </ul>
        </Screen>
      )}
    </Shell>
  );
}

/** The SanoX swan beside a small overline: a quiet signature above the first title. */
function Mark({ text }: { text: string }) {
  return (
    <p className="mb-4 flex items-center gap-2 text-[12px] font-medium text-muted-foreground">
      <Swan size={18} />{text}
    </p>
  );
}
