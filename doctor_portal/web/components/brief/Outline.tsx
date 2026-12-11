"use client";

import { useState } from "react";
import type { SectionId } from "@/lib/types";
import { Icon } from "../Icon";

export function Outline({
  order, titles, current, seen, locked, onMove,
}: {
  order: SectionId[];
  titles: Record<string, string>;
  current: SectionId | null;
  seen: Set<SectionId>;
  locked: boolean;
  onMove: (from: number, to: number) => void;
}) {
  const [dragging, setDragging] = useState<number | null>(null);

  return (
    <nav aria-label="Sections du brief" className="sticky top-[92px] text-[13.5px] max-lg:hidden">
      <h2 className="eyebrow-title mb-2.5">Sections</h2>
      <ol className="m-0 grid list-none gap-0.5 p-0">
        {order.map((id, i) => (
          <li key={id}
            draggable={!locked}
            onDragStart={() => setDragging(i)}
            onDragEnd={() => setDragging(null)}
            onDragOver={(e) => { if (dragging !== null) e.preventDefault(); }}
            onDrop={() => { if (dragging !== null && dragging !== i) onMove(dragging, i); setDragging(null); }}
            className={`group flex items-center gap-0.5 rounded-lg hover:bg-muted focus-within:bg-muted ${dragging === i ? "opacity-50" : ""}`}>
            <a href={`#sec-${id}`} aria-current={current === id ? "true" : undefined}
              className={`flex min-w-0 flex-1 items-center gap-2 px-2 py-1.5 no-underline ${
                current === id ? "font-semibold text-foreground" : "text-muted-foreground"}`}>
              <Icon name="check" className={`size-3.5 text-success ${seen.has(id) ? "" : "invisible"}`} />
              <span className="sr-only">{seen.has(id) ? "lue, " : ""}</span>
              <span className="truncate">{titles[id]}</span>
            </a>
            {!locked && (
              <span className="hidden group-hover:flex group-focus-within:flex">
                <button type="button" disabled={i === 0} onClick={() => onMove(i, i - 1)} aria-label={`Monter ${titles[id]}`}
                  className="grid size-6 place-items-center rounded-chip text-muted-foreground hover:bg-card hover:text-foreground disabled:opacity-30">
                  <Icon name="up" className="size-3.5" />
                </button>
                <button type="button" disabled={i === order.length - 1} onClick={() => onMove(i, i + 1)} aria-label={`Descendre ${titles[id]}`}
                  className="grid size-6 place-items-center rounded-chip text-muted-foreground hover:bg-card hover:text-foreground disabled:opacity-30">
                  <Icon name="down" className="size-3.5" />
                </button>
              </span>
            )}
          </li>
        ))}
      </ol>
      {!locked && (
        <p className="mt-3.5 text-[12.5px] leading-snug text-muted-foreground">
          Glissez ou utilisez les flèches pour réordonner. Votre ordre peut devenir celui par défaut dans Profil.
        </p>
      )}
    </nav>
  );
}
