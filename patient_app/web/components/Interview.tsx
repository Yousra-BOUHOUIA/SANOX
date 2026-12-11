"use client";

import { useEffect, useRef, useState } from "react";
import { api, ApiError, newMessageId } from "@/lib/api";
import type { Dict } from "@/lib/i18n";
import type { SessionView, Turn } from "@/lib/types";
import { ChatInput, FromPatient, FromSanox, Typing } from "./Chat";
import { EmergencyLine, Swan } from "./Shell";

type Action = "answer" | "refuse" | "skip";
interface Pending { id: string; text: string; action: Action; revise: number | null }

const MAX_CHARS = 2000;

export function Interview({ s, d, onSession, confirmStop, setConfirmStop }: {
  s: SessionView;
  d: Dict;
  onSession: (s: SessionView) => void;
  confirmStop: boolean;
  setConfirmStop: (v: boolean) => void;
}) {
  const iv = s.interview!;
  const [draft, setDraft] = useState("");
  const [editing, setEditing] = useState<number | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const endRef = useRef<HTMLDivElement>(null);

  // after the answer panel below has taken its height, so the newest question is never left out of view
  useEffect(() => {
    const id = requestAnimationFrame(() => endRef.current?.scrollIntoView({ block: "end" }));
    return () => cancelAnimationFrame(id);
  }, [iv.turns.length, iv.current?.text, pending, sending, draft === ""]);

  async function submit(p: Pending) {
    setPending(p);
    setSending(true);
    setError(null);
    try {
      const next = p.revise != null
        ? await api("/interview/revise", { n: p.revise, client_msg_id: p.id, text: p.text })
        : await api("/interview/answer", { client_msg_id: p.id, text: p.text, action: p.action });
      setPending(null);
      setDraft("");
      setPicked([]);
      setEditing(null);
      onSession(next);
    } catch (e) {
      // The answer stays on screen, marked as not sent; retrying reuses the same id so it is never recorded twice.
      const err = e as ApiError;
      setError(err.status === 0 ? d.offline : err.status === 503 ? d.unavailable : err.code === "answer_too_long" ? d.tooLong : err.message || d.genericError);
      if (err.status === 409 || err.status === 401) {
        setPending(null);
        api("/session").then(onSession).catch(() => undefined);
      }
    } finally {
      setSending(false);
    }
  }

  function send(action: Action, text: string) {
    const clean = text.trim();
    if (!clean || sending) return;
    submit({ id: newMessageId(), text: clean, action, revise: action === "answer" ? editing : null });
  }

  async function retryEngine() {
    setSending(true);
    setError(null);
    try {
      onSession(await api("/interview/retry", {}));
    } catch (e) {
      setError((e as ApiError).status === 0 ? d.offline : d.unavailable);
    } finally {
      setSending(false);
    }
  }

  async function stop() {
    setSending(true);
    try {
      onSession(await api("/interview/stop", {}));
    } catch (e) {
      setError((e as ApiError).status === 0 ? d.offline : d.genericError);
    } finally {
      setSending(false);
      setConfirmStop(false);
    }
  }

  function startEdit(turn: Turn) {
    setEditing(turn.n);
    setDraft(turn.answer);
    document.getElementById("chat-input")?.focus();
  }

  const coarse = typeof window !== "undefined" && window.matchMedia("(pointer: coarse)").matches;
  const turns = editing != null ? iv.turns.filter((t) => t.n !== editing || pending == null) : iv.turns;
  const waiting = !iv.current && !sending && !pending;
  const progress = iv.progress?.planned ? Math.min(0.92, iv.progress.answered / iv.progress.planned) : null;

  return (
    <>
      {progress != null && (
        <div className="progress mx-5 shrink-0" role="progressbar" aria-label={d.progressHint}
          aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress * 100)}>
          <div style={{ width: `${progress * 100}%` }} />
        </div>
      )}

      <div className="flex-1 overflow-y-auto overscroll-contain bg-background px-4 pt-6 pb-4" aria-live="polite" aria-relevant="additions">
        <header className="mb-7 grid justify-items-center gap-1 text-center">
          <span className="grid size-12 place-items-center rounded-full border border-border bg-card shadow-[var(--e1)]"><Swan size={24} /></span>
          <p className="mt-2 text-[15px] font-semibold">SanoX</p>
          <p className="text-[12.5px] text-muted-foreground"><bdi>{s.category_label}</bdi> · {d.chatRole}</p>
          <p className="mt-1 max-w-[290px] text-[12.5px] leading-[1.7] text-ink-3">{d.inputHint}</p>
        </header>

        <ol className="m-0 grid list-none gap-4 p-0">
          {turns.map((turn) => (
            <li key={turn.n} className="grid gap-2">
              <FromSanox><Question text={turn.question} /></FromSanox>
              <Answer turn={turn} d={d}
                onEdit={iv.can_revise === turn.n && !pending && editing == null ? () => startEdit(turn) : undefined} />
            </li>
          ))}
          {iv.current && !(pending && pending.revise != null) && (
            <li><FromSanox><Question text={iv.current.text} /></FromSanox></li>
          )}
          {pending && (
            <li>
              <FromPatient faded below={!sending && <span className="text-[12px] font-medium text-destructive">{d.notSent}</span>}>
                {pending.action === "refuse" ? d.refusedLabel : pending.action === "skip" ? d.skippedLabel : pending.text}
              </FromPatient>
            </li>
          )}
          {sending && <li><Typing label={d.sending} /></li>}
        </ol>

        {waiting && s.state === "interview" && (
          <div className="mt-5">
            <FromSanox>
              <p className="text-[15px]">{d.unavailable}</p>
              <button type="button" className="btn-link mt-1 min-h-10" onClick={retryEngine}>{d.retry}</button>
            </FromSanox>
          </div>
        )}
        <div ref={endRef} />
      </div>

      <div className="border-t border-border bg-card px-4 pt-3 pb-[max(12px,env(safe-area-inset-bottom))] shadow-[0_-8px_24px_-16px_rgba(27,24,48,.12)]">
        {error && (
          <div role="alert" className="mb-2 flex items-start justify-between gap-3 px-1 text-[13px] text-destructive">
            <span>{error}</span>
            {pending && !sending && <button type="button" className="shrink-0 font-semibold underline" onClick={() => submit(pending)}>{d.retry}</button>}
          </div>
        )}
        {editing != null && (
          <div className="mb-1 flex items-center justify-between px-1 text-[12px] font-medium text-primary">
            <span>{d.editing}</span>
            <button type="button" className="btn-link min-h-10" onClick={() => { setEditing(null); setDraft(""); }}>{d.cancel}</button>
          </div>
        )}
        {iv.current?.choices && !pending && editing == null && !draft && (
          <div className="mb-2.5 grid max-h-[min(32dvh,260px)] gap-2 overflow-y-auto px-0.5 pt-0.5" role="group" aria-label={d.tapAnswer}>
            {iv.current.choices.options.map((o) => {
              const on = picked.includes(o);
              return (
                <button key={o} type="button" disabled={sending} aria-label={o} aria-pressed={iv.current!.choices!.multi ? on : undefined}
                  onClick={() => iv.current!.choices!.multi
                    ? setPicked(on ? picked.filter((x) => x !== o) : [...picked, o])
                    : send("answer", o)}
                  className={`flex min-h-12 items-center justify-between gap-3 rounded-[12px] border px-4 py-2.5 text-start text-[15px] shadow-[var(--e1)] transition-colors
                    ${on ? "border-primary-line bg-primary-soft" : "border-border bg-card hover:border-border-strong"}`}>
                  <bdi dir="auto">{o}</bdi>
                  {iv.current!.choices!.multi && <span aria-hidden="true" className={`grid size-5 shrink-0 place-items-center rounded-[6px] border-[1.5px] text-[12px] ${on ? "border-primary bg-primary text-primary-foreground" : "border-border-strong bg-card"}`}>{on ? "✓" : ""}</span>}
                </button>
              );
            })}
            {iv.current.choices.multi && picked.length > 0 && (
              <button type="button" className="btn btn-primary" disabled={sending} onClick={() => send("answer", picked.join("، "))}>{d.send}</button>
            )}
            <button type="button" className="btn-quiet min-h-10 text-[13px]" onClick={() => document.getElementById("chat-input")?.focus()}>{d.writeOwn}</button>
          </div>
        )}
        {iv.current && !pending && editing == null && (
          <div className="-mx-4 mb-2.5 flex gap-2 overflow-x-auto px-4 [scrollbar-width:none]">
            <button type="button" className="chip" disabled={sending} onClick={() => send("answer", d.dontKnow)}>{d.dontKnow}</button>
            <button type="button" className="chip" disabled={sending} onClick={() => send("refuse", d.refuse)}>{d.refuse}</button>
            <button type="button" className="chip" disabled={sending} onClick={() => send("skip", d.skip)}>{d.skip}</button>
          </div>
        )}
        <ChatInput value={draft} onChange={setDraft} onSubmit={() => send("answer", draft)}
          placeholder={d.placeholder} disabled={!iv.current && editing == null}
          canSend={!!draft.trim() && !sending && !pending} busy={sending} busyLabel={d.sending} sendLabel={d.send} enterSends={!coarse} />
        <div className="mt-2"><EmergencyLine d={d} /></div>
      </div>

      {confirmStop && (
        <div className="fixed inset-0 z-20 flex items-end bg-[rgba(27,24,48,.38)] backdrop-blur-[2px] sm:items-center sm:justify-center" role="dialog" aria-modal="true" aria-labelledby="stop-title"
          onClick={(e) => e.target === e.currentTarget && setConfirmStop(false)}>
          <div className="w-full rounded-t-[16px] bg-card px-5 pt-3 pb-[max(20px,env(safe-area-inset-bottom))] shadow-[var(--e2)] sm:max-w-[420px] sm:rounded-[16px] sm:pt-6">
            <span aria-hidden="true" className="mx-auto mb-5 block h-1 w-9 rounded-full bg-border sm:hidden" />
            <p id="stop-title" className="t-section">{d.stopConfirm}</p>
            <div className="mt-5 grid gap-2.5">
              <button type="button" className="btn w-full !text-destructive" disabled={sending} onClick={stop}>{d.stopYes}</button>
              <button type="button" className="btn btn-primary w-full" autoFocus onClick={() => setConfirmStop(false)}>{d.stopNo}</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

function Question({ text }: { text: string }) {
  // SanoX speaks in Naskh, like a note written by the clinic; the patient's words stay in the plain text face.
  return <bdi dir="auto" className="display block whitespace-pre-wrap text-[15px] leading-[1.75]">{text}</bdi>;
}

function Answer({ turn, d, onEdit }: { turn: Turn; d: Dict; onEdit?: () => void }) {
  const label = turn.response_status === "refused" ? d.refusedLabel : turn.response_status === "skipped" ? d.skippedLabel : null;
  return (
    <FromPatient muted={!!label} below={onEdit && <button type="button" className="btn-link min-h-8 text-[12px]" onClick={onEdit}>{d.edit}</button>}>
      {label ?? turn.answer}
    </FromPatient>
  );
}
