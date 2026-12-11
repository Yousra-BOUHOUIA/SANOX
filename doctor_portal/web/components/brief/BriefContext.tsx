"use client";

import { createContext, useContext } from "react";
import type { Report, ReviewData } from "@/lib/types";

export interface BriefCtx {
  report: Report;
  draft: ReviewData;
  locked: boolean;
  change: (patch: ReviewData, undoText?: string) => void;
}

export const BriefContext = createContext<BriefCtx | null>(null);

export function useBrief() {
  const ctx = useContext(BriefContext);
  if (!ctx) throw new Error("useBrief outside BriefContext");
  return ctx;
}
