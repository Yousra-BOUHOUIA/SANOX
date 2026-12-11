"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { d } from "@/lib/i18n";
import type { SessionView } from "@/lib/types";
import { Closed } from "@/components/Closed";
import { Interview } from "@/components/Interview";
import { Waiting } from "@/components/Waiting";
import { HeaderButton, Notice, Shell, Spinner } from "@/components/Shell";
import { Consent, Identity, Welcome } from "@/components/Steps";

/** The whole patient journey after the QR code: the server's session state decides which screen is shown. */
export default function ConsultationPage() {
  const [s, setS] = useState<SessionView | null>(null);
  const [fatal, setFatal] = useState<"no_session" | "network" | null>(null);
  const [started, setStarted] = useState(false);   // welcome -> consent is a screen change only
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmStop, setConfirmStop] = useState(false);

  const load = useCallback(async () => {
    setFatal(null);
    try {
      setS(await api("/session"));
    } catch (e) {
      setFatal((e as ApiError).status === 401 ? "no_session" : "network");
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  async function act(path: string, body: unknown) {
    setBusy(true);
    setError(null);
    try {
      setS(await api(path, body));
    } catch (e) {
      const err = e as ApiError;
      if (err.status === 401) setFatal("no_session");
      else setError(err.status === 0 ? d.offline : err.message || d.genericError);
    } finally {
      setBusy(false);
    }
  }

  if (fatal === "no_session") {
    return (
      <Shell>
        <Notice title={d.scanTitle} action={<a href="/" className="btn btn-primary">{d.backHome}</a>}><p>{d.scanBody}</p></Notice>
      </Shell>
    );
  }
  if (fatal === "network") {
    return (
      <Shell>
        <Notice title={d.genericError} action={<button type="button" className="btn btn-primary" onClick={load}>{d.retry}</button>}>
          <p>{d.offline}</p>
        </Notice>
      </Shell>
    );
  }
  if (!s) return <Shell><Spinner label={d.loading} /></Shell>;

  const inInterview = s.state === "interview";
  const waiting = s.state === "closed" && !!s.waiting;
  const header = inInterview
    ? <button type="button" className="inline-flex h-9 items-center rounded-[8px] border border-border bg-card px-3.5 text-[13px] font-medium text-foreground shadow-[var(--e1)] hover:border-border-strong" onClick={() => setConfirmStop(true)}>{d.stop}</button>
    : s.signed_in
      ? <HeaderButton icon="home" label={d.toHome} href="/visite" />  // the visit stays listed there
      : s.category_label;

  return (
    <Shell aside={header} fill={inInterview || waiting}>
      {s.state === "welcome" && !started && !s.signed_in && <Welcome d={d} onStart={() => setStarted(true)} />}
      {s.state === "welcome" && (started || s.signed_in) && <Consent s={s} d={d} act={act} busy={busy} />}
      {s.state === "identity" && <Identity s={s} d={d} act={act} busy={busy} error={error} />}
      {inInterview && <Interview s={s} d={d} onSession={setS} confirmStop={confirmStop} setConfirmStop={setConfirmStop} />}
      {waiting && <Waiting s={s} d={d} onSession={setS} />}
      {s.state === "closed" && !waiting && <Closed s={s} d={d} />}
      {s.state === "declined" && <Notice title={d.declinedTitle}><p>{d.declinedBody}</p></Notice>}
      {s.state === "wrong_patient" && <Notice title={d.wrongTitle}><p>{d.wrongBody}</p></Notice>}
      {s.state === "expired" && <Notice title={d.expiredTitle} action={<a href="/" className="btn btn-primary">{d.backHome}</a>}><p>{d.scanBody}</p></Notice>}
      {error && s.state !== "identity" && !inInterview && (
        <p role="alert" className="mx-5 mb-6 text-[13px] text-destructive">{error}</p>
      )}
    </Shell>
  );
}
