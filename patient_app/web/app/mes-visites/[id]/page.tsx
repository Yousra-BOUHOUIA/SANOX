"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { d } from "@/lib/i18n";
import type { VisitDetail } from "@/lib/types";
import { EmergencyLine, HeaderButton, Notice, Screen, Shell, Spinner, Title } from "@/components/Shell";
import { VisitState, visitDay } from "@/components/Visits";

/** One past or current visit, read-only: where it stands and the answers the patient gave, as they gave them. */
export default function VisitPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [v, setV] = useState<VisitDetail | null>(null);
  const [missing, setMissing] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<VisitDetail>(`/account/consultations/${encodeURIComponent(id)}`).then(setV).catch((e: ApiError) => {
      if (e.status === 401) router.replace("/");
      else setMissing(true);
    });
  }, [id, router]);

  async function resume() {
    if (!v?.doctor_id) return;
    setBusy(true);
    try {
      await api("/account/visit", { doctor_id: v.doctor_id });
      router.push("/consultation");
    } catch {
      setBusy(false);
    }
  }

  const back = <Link href="/visite" className="btn-link">{d.toHome}</Link>;
  if (missing) return <Shell><Screen actions={back}><Notice title={d.visitNotFound} /></Screen></Shell>;
  if (!v) return <Shell><Spinner label={d.loading} /></Shell>;

  return (
    <Shell aside={<HeaderButton icon="back" label={d.toHome} href="/visite" />}>
      <Screen actions={v.status === "escalated" ? <EmergencyLine d={d} /> : undefined}>
        <p className="t-eyebrow"><bdi dir="ltr">{visitDay(v.date)}</bdi>{v.ticket && <> · {d.ticketLabel} <bdi dir="ltr">{v.ticket}</bdi></>}</p>
        <Title><bdi dir="ltr">{v.doctor ?? "—"}</bdi></Title>
        <p className="text-[13px] text-muted-foreground"><bdi dir="ltr">{v.specialty}</bdi></p>

        <div className="card mt-5 px-4 py-3.5">
          <VisitState v={v} />
        </div>
        {v.status === "escalated" && <p className="mt-3 text-[13px] leading-relaxed">{d.escalatedNote}</p>}

        {v.resumable && (
          <button type="button" className="btn btn-primary mt-4" disabled={busy} onClick={resume}>
            {busy ? d.loading : v.status === "in_progress" ? d.continueVisit : d.startVisit}
          </button>
        )}

        <h2 className="t-section mt-9">{d.answersTitle}</h2>
        <p className="t-note mt-1">{d.answersNote}</p>
        {v.answers.length === 0 ? (
          <p className="mt-4 text-[13px] text-muted-foreground">{d.noAnswers}</p>
        ) : (
          <ol className="card mt-4 divide-y divide-border px-4">
            {v.answers.map((a) => (
              <li key={a.n} className="py-3.5">
                <p className="text-[12.5px] leading-[1.65] text-muted-foreground">{a.question}</p>
                {a.status === "refused" || a.status === "skipped" ? (
                  <p className="mt-1 text-[15px] italic text-muted-foreground">
                    {a.status === "refused" ? d.refusedLabel : d.skippedLabel}
                  </p>
                ) : (
                  <p dir="auto" className="mt-1 text-[15px]">{a.answer}</p>
                )}
              </li>
            ))}
          </ol>
        )}
      </Screen>
    </Shell>
  );
}
