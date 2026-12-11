"use client";

import { useRef } from "react";

/** Four boxes for the secret code. Digits only, typed left to right whatever the page direction. */
export function CodeInput({ value, onChange, label, hint, autoFocus, id }: {
  value: string;
  onChange: (v: string) => void;
  label: string;
  hint?: string;
  autoFocus?: boolean;
  id: string;
}) {
  const ref = useRef<HTMLInputElement>(null);
  return (
    <div className="grid gap-2">
      <label htmlFor={id} className="label">{label}</label>
      {hint && <p className="-mt-1 text-[12px] text-muted-foreground">{hint}</p>}
      <div dir="ltr" className="relative flex justify-center gap-3" onClick={() => ref.current?.focus()}>
        {[0, 1, 2, 3].map((i) => (
          <span key={i} aria-hidden="true"
            className={`grid size-14 place-items-center rounded-[12px] border bg-card text-[20px] font-semibold
              ${value.length === i ? "border-primary shadow-[0_0_0_3px_color-mix(in_srgb,var(--primary)_12%,transparent)]" : "border-border-strong/40"}`}>
            {value[i] ? "•" : ""}
          </span>
        ))}
        {/* A password field, so the digits are masked everywhere: copy, autofill highlight, screen readers. */}
        <input ref={ref} id={id} type="password" value={value} autoFocus={autoFocus} inputMode="numeric"
          autoComplete="off" pattern="[0-9]*" maxLength={4} aria-label={label}
          onChange={(e) => onChange(e.target.value.replace(/\D/g, "").slice(0, 4))}
          onCopy={(e) => e.preventDefault()}
          className="absolute inset-0 size-full cursor-pointer text-transparent caret-transparent opacity-0 select-none" />
      </div>
    </div>
  );
}

/** Answers as large rows to tap. One choice (radio) or several (checkbox); "nothing" clears the others. */
export function OptionList({ name, options, multi, selected, onToggle }: {
  name: string;
  options: { value: string; label: string; fr?: string | null }[];
  multi: boolean;
  selected: string[];
  onToggle: (value: string) => void;
}) {
  return (
    <div role={multi ? "group" : "radiogroup"} className="grid gap-2.5">
      {options.map((o) => (
        <label key={o.value} className="choice">
          <input type={multi ? "checkbox" : "radio"} name={name} value={o.value}
            checked={selected.includes(o.value)} onChange={() => onToggle(o.value)} />
          <span className="grid">
            <bdi dir="auto">{o.label}</bdi>
            {o.fr && <bdi dir="ltr" lang="fr" className="justify-self-start text-[12px] text-muted-foreground">{o.fr}</bdi>}
          </span>
        </label>
      ))}
    </div>
  );
}
