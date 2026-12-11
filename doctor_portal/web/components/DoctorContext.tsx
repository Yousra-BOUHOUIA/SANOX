"use client";

import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { matcher, type AbbrMatcher } from "@/lib/abbreviations";
import type { AbbreviationDictionary, Doctor } from "@/lib/types";

interface Ctx {
  me: Doctor;
  setMe: (d: Doctor) => void;
  abbr: AbbrMatcher | null;
}

const DoctorCtx = createContext<Ctx | null>(null);

export function DoctorProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Doctor | null>(null);
  const [dict, setDict] = useState<AbbreviationDictionary | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    api<Doctor>("/me").then(setMe).catch(() => setFailed(true));
    api<{ entries: AbbreviationDictionary }>("/abbreviations").then((r) => setDict(r.entries)).catch(() => setDict({}));
  }, []);

  const abbr = useMemo(() => (dict ? matcher(dict) : null), [dict]);

  if (failed) {
    return (
      <p className="p-10 text-[13.5px] text-muted-foreground">
        Le serveur SanoX ne répond pas. Vérifiez qu&apos;il est démarré, puis rechargez la page.
      </p>
    );
  }
  if (!me) return <div className="h-dvh" aria-busy="true" />;
  return <DoctorCtx.Provider value={{ me, setMe, abbr }}>{children}</DoctorCtx.Provider>;
}

export function useDoctor() {
  const ctx = useContext(DoctorCtx);
  if (!ctx) throw new Error("useDoctor outside DoctorProvider");
  return ctx;
}
