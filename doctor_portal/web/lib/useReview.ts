"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import type { AbbreviationEntry, ReportResponse, ReviewData } from "./types";

export type SaveState = "saved" | "saving" | "error" | "conflict";
export interface Toast { id: number; text: string; undo?: () => void }

type MapKey = "edits" | "abbreviation_choices";
const MAP_KEYS: MapKey[] = ["edits", "abbreviation_choices"];

const dropEmpty = (m: Record<string, string> = {}) =>
  Object.fromEntries(Object.entries(m).filter(([, v]) => v !== "" && v != null));

/** The doctor's review of one brief: local draft, debounced autosave with optimistic revisions, undo, sign. */
export function useReview(recordId: string, initial: ReportResponse["review"]) {
  const [draft, setDraft] = useState<ReviewData>(initial.data);
  const [state, setState] = useState(initial.state);
  const [version, setVersion] = useState(initial.version);
  const [saveState, setSaveState] = useState<SaveState>("saved");
  const [toast, setToast] = useState<Toast | null>(null);
  const [blocked, setBlocked] = useState<AbbreviationEntry[]>([]);

  const draftRef = useRef(draft);
  const rev = useRef(initial.rev);
  const pending = useRef<ReviewData>({});
  const running = useRef<Promise<void> | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const url = `/reports/${encodeURIComponent(recordId)}`;

  const queue = useCallback((patch: ReviewData) => {
    const p = pending.current as Record<string, unknown>;
    for (const [k, v] of Object.entries(patch)) {
      p[k] = MAP_KEYS.includes(k as MapKey) ? { ...(p[k] as object), ...(v as object) } : v;
    }
  }, []);

  const flush = useCallback(async (): Promise<void> => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    if (running.current) {
      await running.current;
      return flush();
    }
    const changes = pending.current;
    if (!Object.keys(changes).length) return;
    pending.current = {};
    setSaveState("saving");
    running.current = (async () => {
      try {
        const res = await api<{ rev: number }>(`${url}/review`, { method: "PATCH", json: { rev: rev.current, changes } });
        rev.current = res.rev;
        setState((s) => (s === "new" ? "seen" : s));
        setSaveState(Object.keys(pending.current).length ? "saving" : "saved");
      } catch (e) {
        if (e instanceof ApiError && (e.status === 409 || e.status === 423)) {
          setSaveState("conflict");
        } else {
          queue(changes); // keep them for the next attempt
          setSaveState("error");
        }
      } finally {
        running.current = null;
      }
    })();
    await running.current;
    if (Object.keys(pending.current).length) return flush();
  }, [queue, url]);

  const change = useCallback((patch: ReviewData, undoText?: string) => {
    const before: ReviewData = {};
    const cur = draftRef.current as Record<string, unknown>;
    for (const [k, v] of Object.entries(patch)) {
      if (MAP_KEYS.includes(k as MapKey)) {
        const prevMap = (cur[k] as Record<string, string>) ?? {};
        (before as Record<string, unknown>)[k] = Object.fromEntries(Object.keys(v as object).map((id) => [id, prevMap[id] ?? ""]));
      } else {
        (before as Record<string, unknown>)[k] = cur[k] ?? (k === "exam_items" ? [] : k === "headline" || k === "note" ? "" : null);
      }
    }
    const next = { ...draftRef.current } as Record<string, unknown>;
    for (const [k, v] of Object.entries(patch)) {
      next[k] = MAP_KEYS.includes(k as MapKey) ? dropEmpty({ ...(next[k] as Record<string, string>), ...(v as Record<string, string>) }) : v;
    }
    draftRef.current = next as ReviewData;
    setDraft(draftRef.current);
    queue(patch);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => void flush(), 700);
    setSaveState("saving");
    if (undoText) setToast({ id: Date.now(), text: undoText, undo: () => change(before) });
  }, [flush, queue]);

  // Unsaved work: warn on tab close, and send what is left when leaving the page inside the app.
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (Object.keys(pending.current).length || running.current) e.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
      if (Object.keys(pending.current).length) {
        void fetch(`/api${url}/review`, {
          method: "PATCH", keepalive: true, credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ rev: rev.current, changes: pending.current }),
        });
      }
    };
  }, [url]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 6000);
    return () => clearTimeout(t);
  }, [toast]);

  const markSeen = useCallback(async () => {
    await api(`${url}/seen`, { method: "POST" });
    setState((s) => (s === "new" ? "seen" : s));
  }, [url]);

  const sign = useCallback(async () => {
    await flush();
    try {
      const res = await api<{ rev: number; version: number }>(`${url}/sign`, { method: "POST", json: { rev: rev.current } });
      rev.current = res.rev;
      setVersion(res.version);
      setState("signed");
      setBlocked([]);
      setToast({ id: Date.now(), text: `Brief signé · version ${res.version}` });
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.status === 422) {
        const detail = e.detail as { abbreviations?: AbbreviationEntry[] } | undefined;
        setBlocked(detail?.abbreviations ?? []);
      } else if (e instanceof ApiError && e.status === 409) {
        setSaveState("conflict");
      } else {
        setToast({ id: Date.now(), text: e instanceof Error ? e.message : "Signature impossible." });
      }
      return false;
    }
  }, [flush, url]);

  const reopen = useCallback(async () => {
    const res = await api<{ rev: number }>(`${url}/reopen`, { method: "POST" });
    rev.current = res.rev;
    setState("seen");
  }, [url]);

  return { draft, state, version, saveState, toast, setToast, blocked, change, flush, markSeen, sign, reopen };
}
