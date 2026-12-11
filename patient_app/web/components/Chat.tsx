"use client";

import { useLayoutEffect, useRef } from "react";
import { Swan } from "./Shell";

const BOX_MAX = 128;  // about five lines, then the box scrolls

export function Avatar() {
  return (
    <span className="grid size-8 shrink-0 place-items-center rounded-full border border-border bg-card shadow-[var(--e1)]" aria-hidden="true">
      <Swan size={17} />
    </span>
  );
}

/** SanoX speaking: avatar on the reading side, white bubble. */
export function FromSanox({ children, label, tone, wide }: { children: React.ReactNode; label?: string; tone?: "urgent"; wide?: boolean }) {
  return (
    <div className="msg flex items-end gap-2">
      <Avatar />
      <div className={`${wide ? "max-w-[88%]" : "max-w-[80%]"} rounded-[16px] rounded-es-[4px] border px-4 py-3 shadow-[var(--e1)] ${tone === "urgent" ? "border-destructive/25 bg-danger-soft text-destructive" : "border-border bg-card"}`}>
        {label && <span className="sr-only">{label}</span>}
        {children}
      </div>
    </div>
  );
}

/** The patient's own words: soft indigo, on the other side. */
export function FromPatient({ children, muted, faded, below }: { children: React.ReactNode; muted?: boolean; faded?: boolean; below?: React.ReactNode }) {
  return (
    <div className={`msg grid justify-items-end gap-1 ${faded ? "opacity-60" : ""}`}>
      <div className={`max-w-[80%] rounded-[16px] rounded-ee-[4px] px-4 py-2.5 text-[15px] leading-[1.7] ${muted ? "border border-dashed border-border-strong text-muted-foreground" : "border border-primary-line/60 bg-primary-soft text-foreground"}`}>
        <bdi dir="auto" className="block whitespace-pre-wrap [overflow-wrap:anywhere]">{children}</bdi>
      </div>
      {below}
    </div>
  );
}

export function Typing({ label }: { label: string }) {
  return (
    <FromSanox label={label}>
      <span className="typing flex h-6 items-center gap-1.5" aria-hidden="true">
        <span className="size-1.5 rounded-full bg-muted-foreground" /><span className="size-1.5 rounded-full bg-muted-foreground" /><span className="size-1.5 rounded-full bg-muted-foreground" />
      </span>
    </FromSanox>
  );
}

/** One rounded field with the send button inside it, as in any messaging app. */
export function ChatInput({ value, onChange, onSubmit, placeholder, disabled, canSend, busyLabel, sendLabel, busy, enterSends, before }: {
  value: string; onChange: (v: string) => void; onSubmit: () => void; placeholder: string;
  disabled?: boolean; canSend: boolean; busy?: boolean; busyLabel: string; sendLabel: string; enterSends?: boolean; before?: React.ReactNode;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, BOX_MAX)}px`;
    el.style.overflowY = el.scrollHeight > BOX_MAX ? "auto" : "hidden";
  }, [value]);

  return (
    <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); onSubmit(); }}>
      {before}
      <div className="composer flex min-w-0 flex-1 items-end rounded-[16px] border border-border-strong bg-card ps-4 pe-1.5 shadow-[var(--e1)] transition-[border-color,box-shadow]">
        <textarea ref={ref} id="chat-input" rows={1} dir="auto" value={value} maxLength={2000} disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (enterSends && e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              onSubmit();
            }
          }}
          placeholder={placeholder} aria-label={placeholder}
          autoCapitalize="sentences" autoCorrect="off" spellCheck={false} enterKeyHint="send"
          className="min-h-12 min-w-0 flex-1 resize-none overflow-hidden bg-transparent py-3 text-[15px] leading-6 outline-none placeholder:text-muted-foreground disabled:opacity-50" />
        <button type="submit" disabled={!canSend} aria-label={busy ? busyLabel : sendLabel}
          className="my-1.5 grid size-9 shrink-0 place-items-center rounded-full bg-primary text-primary-foreground transition-[opacity,transform] active:scale-95 disabled:bg-border disabled:text-muted-foreground">
          <svg viewBox="0 0 24 24" className="size-[18px] rtl:-scale-x-100" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M5 12h14M13 6l6 6-6 6" />
          </svg>
        </button>
      </div>
    </form>
  );
}
