"use client";

import type { Dict } from "@/lib/i18n";
import type { SessionView } from "@/lib/types";
import { Notice, PhoneIcon } from "./Shell";

export function Closed({ s, d }: { s: SessionView; d: Dict }) {
  const type = s.closing?.type ?? "incomplete";
  const copy = d.closed[type];
  const turns = s.interview?.turns ?? [];
  return (
    <Notice tone={type === "escalated" ? "urgent" : undefined} title={copy.title} action={type === "escalated" ? (
      <>
        <a href="tel:14" className="btn border-transparent bg-destructive text-white active:opacity-90">
          <PhoneIcon className="size-[18px]" />{d.call14} · {d.civilProtection}
        </a>
        <p className="text-center text-[13px] text-muted-foreground">{d.orReception}</p>
      </>
    ) : undefined}>
      {s.closing?.text && <p className="text-[15px] font-medium" dir="auto">{s.closing.text}</p>}
      <p>{copy.body}</p>
      <p className="t-note">{d.noDiagnosis}</p>
      {turns.length > 0 && type !== "escalated" && (
        <details className="card group mt-6 px-4">
          <summary className="flex min-h-12 cursor-pointer list-none items-center justify-between font-medium">
            {d.yourAnswers} ({turns.length})
            <svg viewBox="0 0 24 24" className="size-4 text-muted-foreground transition-transform group-open:rotate-180" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
          </summary>
          <ol className="m-0 grid list-none gap-4 p-0 pb-2 text-[13px]">
            {turns.map((t) => (
              <li key={t.n}>
                <bdi dir="auto" className="block text-muted-foreground">{t.question}</bdi>
                <bdi dir="auto" className="block whitespace-pre-wrap">
                  {t.response_status === "refused" ? d.refusedLabel : t.response_status === "skipped" ? d.skippedLabel : t.answer}
                </bdi>
              </li>
            ))}
          </ol>
        </details>
      )}
    </Notice>
  );
}
