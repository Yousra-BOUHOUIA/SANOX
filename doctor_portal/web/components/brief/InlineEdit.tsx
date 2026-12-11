"use client";

import { useEffect, useRef, useState } from "react";

/** A value that turns into a text box on click. Enter saves, Shift+Enter adds a line, Escape cancels. */
export function InlineEdit({
  value, onSave, locked, label, className = "", children,
}: {
  value: string;
  onSave: (text: string) => void;
  locked: boolean;
  label: string;
  className?: string;
  children: React.ReactNode;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(value);
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (!editing || !box.current) return;
    box.current.focus();
    box.current.select();
    fit(box.current);
  }, [editing]);

  if (locked) return <span className={className}>{children}</span>;

  if (!editing) {
    return (
      <button type="button" aria-label={`Modifier : ${label}`} title="Cliquer pour corriger"
        onClick={() => { setText(value); setEditing(true); }}
        className={`-ml-1 rounded-chip border border-transparent px-1 py-px text-left hover:bg-muted ${className}`}>
        {children}
      </button>
    );
  }

  const commit = () => {
    setEditing(false);
    const t = text.trim();
    if (t && t !== value.trim()) onSave(t);
  };

  return (
    <textarea ref={box} aria-label={label} value={text} rows={1}
      onChange={(e) => { setText(e.target.value); fit(e.target); }}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); commit(); }
        if (e.key === "Escape") { e.preventDefault(); setEditing(false); }
      }}
      className={`textarea -ml-1 block resize-none px-1 py-px ${className}`} />
  );
}

function fit(el: HTMLTextAreaElement) {
  el.style.height = "auto";
  el.style.height = `${el.scrollHeight + 2}px`;
}
