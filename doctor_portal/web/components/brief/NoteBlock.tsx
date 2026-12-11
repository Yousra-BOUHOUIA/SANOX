"use client";

import { useEffect, useState } from "react";
import { useBrief } from "./BriefContext";

export function NoteBlock() {
  const { draft, change, locked } = useBrief();
  const [text, setText] = useState(draft.note ?? "");

  // An undo of the note comes back through the draft.
  useEffect(() => setText(draft.note ?? ""), [draft.note]);

  if (locked) {
    return draft.note
      ? <p className="whitespace-pre-wrap text-[15px]">{draft.note}</p>
      : <p className="text-[13.5px] text-muted-foreground">Pas de note.</p>;
  }
  return (
    <label className="block">
      <span className="sr-only">Note du médecin</span>
      <textarea className="textarea min-h-28 resize-y" value={text} placeholder="Vos observations. Enregistrées automatiquement."
        onChange={(e) => { setText(e.target.value); change({ note: e.target.value }); }} />
    </label>
  );
}
