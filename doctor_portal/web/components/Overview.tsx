"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { QueueItem } from "@/lib/types";

interface Counts { patients: number; unseen: number; toSign: number; escalated: number; incomplete: number }

/** Counts from the doctor's own consultations, each a way into the matching list. Not a decoration: a number the
 *  doctor can act on, or nothing. */
export function Overview() {
  const [c, setC] = useState<Counts | null>(null);

  useEffect(() => {
    Promise.all([
      api<{ items: QueueItem[] }>("/consultations?status=all"),
      api<{ items: unknown[] }>("/patients"),
    ]).then(([cons, pats]) => {
      const items = cons.items;
      setC({
        patients: pats.items.length,
        unseen: items.filter((i) => i.review_state === "new").length,
        toSign: items.filter((i) => i.review_state !== "signed").length,
        escalated: items.filter((i) => i.closing_type === "escalated" && i.review_state !== "signed").length,
        incomplete: items.filter((i) => i.closing_type === "incomplete" && i.review_state !== "signed").length,
      });
    }).catch(() => setC(null));
  }, []);

  if (!c) return null;
  const cells: { n: number; label: string; href: string; tone?: string; dot?: string }[] = [
    { n: c.patients, label: c.patients > 1 ? "patients suivis" : "patient suivi", href: "/patients" },
    { n: c.unseen, label: c.unseen > 1 ? "non lues" : "non lue", href: "/consultations?status=unseen" },
    { n: c.toSign, label: "à signer", href: "/consultations?status=to_sign" },
    { n: c.escalated, label: "orientées en urgence", href: "/consultations?status=escalated", tone: c.escalated ? "text-destructive" : undefined, dot: "bg-destructive" },
    { n: c.incomplete, label: c.incomplete > 1 ? "incomplètes" : "incomplète", href: "/consultations?status=incomplete", dot: "bg-warning" },
  ];
  return (
    <nav aria-label="Vue d'ensemble" className="mb-8 grid grid-cols-5 gap-3 max-md:grid-cols-3 max-sm:grid-cols-2">
      {cells.map((cell) => (
        <Link key={cell.href} href={cell.href}
          className="panel group px-4 pt-3.5 pb-3 transition-colors hover:border-border-strong">
          <span className="flex items-center gap-1.5 text-[12.5px] text-muted-foreground">
            {cell.dot && <span aria-hidden="true" className={`size-1.5 rounded-full ${cell.n ? cell.dot : "bg-border-strong"}`} />}
            {cell.label}
          </span>
          <span className={`mt-1 block text-[26px] leading-none font-semibold tracking-[-0.02em] tabular-nums ${cell.tone ?? ""}`}>{cell.n}</span>
        </Link>
      ))}
    </nav>
  );
}
