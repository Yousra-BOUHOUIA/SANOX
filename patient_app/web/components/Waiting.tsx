"use client";

import { useEffect, useRef, useState } from "react";
import { api, ApiError, newMessageId } from "@/lib/api";
import type { Dict } from "@/lib/i18n";
import type { ChatMessage, SessionView } from "@/lib/types";
import { ChatInput, FromPatient, FromSanox, Typing } from "./Chat";
import { EmergencyLine } from "./Shell";

const REFRESH_MS = 20000;  // the queue moves on the clinic's side

/** After the interview: the queue, and a way to add something or ask while waiting. SanoX passes things on; it does not answer. */
export function Waiting({ s, d, onSession }: { s: SessionView; d: Dict; onSession: (s: SessionView) => void }) {
  const w = s.waiting!;
  const messages = s.messages ?? [];
  const [draft, setDraft] = useState("");
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const t = setInterval(() => { if (!document.hidden) api("/session").then(onSession).catch(() => undefined); }, REFRESH_MS);
    return () => clearInterval(t);
  }, [onSession]);

  useEffect(() => { if (messages.length) endRef.current?.scrollIntoView({ block: "end", behavior: "smooth" }); }, [messages.length, sending]);

  async function send() {
    const text = draft.trim();
    if (!text || sending) return;
    const id = pendingId ?? newMessageId();  // a retry reuses the id: never recorded twice
    setPendingId(id);
    setSending(true);
    setError(null);
    try {
      onSession(await api("/messages", { client_msg_id: id, text }));
      setDraft("");
      setPendingId(null);
    } catch (err) {
      const x = err as ApiError;
      setError(x.status === 0 ? d.offline : x.code === "answer_too_long" ? d.tooLong : d.genericError);
    } finally {
      setSending(false);
    }
  }

  return (
    <>
      <div className="flex-1 overflow-y-auto overscroll-contain bg-background px-4 pt-5 pb-4">
        <p className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
          <CheckIcon />{d.sentStatus[s.closing?.type ?? "completed"]}
        </p>

        <section aria-live="polite" className="mt-3 rounded-[16px] bg-primary px-5 py-5 text-primary-foreground shadow-[var(--e2)]">
          {w.doctor && <p className="mb-2 text-[12px] text-primary-foreground/75"><bdi dir="ltr">{w.doctor}</bdi></p>}
          {w.called ? (
            <>
              <p className="text-[20px] leading-[1.4] font-semibold">{d.calledTitle}</p>
              <p className="mt-1 text-[13px] text-primary-foreground/80">{d.calledBody}</p>
            </>
          ) : (
            <>
              <p className="text-[20px] leading-[1.4] font-semibold">{d.ahead(w.ahead)}</p>
              <p className="mt-1 text-[13px] text-primary-foreground/80">
                {w.minutes ? d.waitEstimate(w.minutes[0], w.minutes[1]) : d.nextEstimate}
              </p>
            </>
          )}
        </section>
        <p className="mt-2 text-[12px] text-muted-foreground">{d.arrivalOrder}</p>

        <ol className="m-0 mt-6 grid list-none gap-4 p-0">
          <li>
            <FromSanox wide>
              <p className="t-body">{d.waitingIntro}</p>
              <p className="mt-1 text-[12px] text-muted-foreground">{d.waitingNote}</p>
            </FromSanox>
          </li>
          {messages.map((m) => <Line key={m.n} m={m} d={d} />)}
          {sending && <li><Typing label={d.sending} /></li>}
        </ol>
        <div ref={endRef} />
      </div>

      <div className="border-t border-border bg-card px-4 pt-3 pb-[max(12px,env(safe-area-inset-bottom))] shadow-[0_-8px_24px_-16px_rgba(27,24,48,.12)]">
        {error && (
          <p role="alert" className="mt-2 flex items-center justify-between gap-3 px-1 text-[13px] text-destructive">
            <span>{error}</span>
            {pendingId && !sending && <button type="button" className="shrink-0 font-semibold underline" onClick={() => send()}>{d.retry}</button>}
          </p>
        )}
        <div className="mt-2.5">
          <ChatInput value={draft} onChange={setDraft} onSubmit={send} placeholder={d.addPlaceholder}
            canSend={!!draft.trim() && !sending} busy={sending} busyLabel={d.sending} sendLabel={d.send}
            before={
              <button type="button" className="pill shrink-0" onClick={() => setHistory(true)} aria-label={d.history}>
                <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v16H6.5A2.5 2.5 0 0 0 4 21.5zM4 5.5v16" /></svg>
                {d.history}
              </button>
            } />
        </div>
        <div className="mt-2"><EmergencyLine d={d} /></div>
      </div>

      {history && <History s={s} d={d} onClose={() => setHistory(false)} />}
    </>
  );
}

function Line({ m, d }: { m: ChatMessage; d: Dict }) {
  if (m.author === "patient") {
    return (
      <li>
        <FromPatient below={m.kind === "for_doctor" && (
          <span className="flex items-center gap-1 text-[12px] font-medium text-aqua-strong"><CheckIcon />{d.sentToDoctor}</span>
        )}>{m.text}</FromPatient>
      </li>
    );
  }
  if (m.kind === "clinic_answer") {
    return (
      <li>
        <FromSanox>
          <bdi dir="auto" className="block text-[15px]">{m.text}</bdi>
          <span className="mt-1.5 flex items-center gap-1.5 border-t border-border pt-1.5 text-[12px] text-muted-foreground">
            <svg viewBox="0 0 24 24" className="size-3.5" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13h6M9 17h6" /></svg>
            {d.clinicSource}
          </span>
        </FromSanox>
      </li>
    );
  }
  if (m.kind === "urgent") {
    return (
      <li>
        <FromSanox tone="urgent">
          <p className="text-[15px] font-medium">
            {d.urgentReply} <a href="tel:14" className="font-semibold underline underline-offset-4">{d.call14}</a> {d.orReception}
          </p>
        </FromSanox>
      </li>
    );
  }
  return <li><FromSanox><p className="text-[15px]">{d.forwardedReply}</p></FromSanox></li>;
}

function History({ s, d, onClose }: { s: SessionView; d: Dict; onClose: () => void }) {
  const turns = s.interview?.turns ?? [];
  return (
    <div className="fixed inset-0 z-20 flex items-end bg-[rgba(27,24,48,.38)] backdrop-blur-[2px] sm:items-center sm:justify-center" role="dialog" aria-modal="true" aria-labelledby="history-title"
      onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="flex max-h-[min(85dvh,720px)] w-full flex-col rounded-t-[16px] bg-card shadow-[var(--e2)] sm:max-w-[480px] sm:rounded-[16px]">
        <div className="flex items-center justify-between border-b border-border px-5 py-3">
          <h2 id="history-title" className="t-section">{d.yourAnswers}</h2>
          <button type="button" className="btn-link" autoFocus onClick={onClose}>{d.close}</button>
        </div>
        <ol className="m-0 grid list-none gap-5 overflow-y-auto px-6 py-5 pb-[max(20px,env(safe-area-inset-bottom))]">
          {turns.map((t) => (
            <li key={t.n} className="grid gap-1.5">
              <FromSanox><bdi dir="auto" className="block text-[15px] leading-[1.75]">{t.question}</bdi></FromSanox>
              <FromPatient muted={t.response_status !== "answered"}>
                {t.response_status === "refused" ? d.refusedLabel : t.response_status === "skipped" ? d.skippedLabel : t.answer}
              </FromPatient>
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}

function CheckIcon() {
  return <svg viewBox="0 0 24 24" className="size-3.5 shrink-0" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg>;
}
