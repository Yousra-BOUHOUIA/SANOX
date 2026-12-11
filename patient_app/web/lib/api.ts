import type { SessionView } from "./types";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

/** status 0 = the request never reached the server (offline, timeout). */
export async function api<T = SessionView>(path: string, json?: unknown, timeoutMs = 25000, method?: "PUT"): Promise<T> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method: method ?? (json === undefined ? "GET" : "POST"),
      credentials: "same-origin",
      headers: json === undefined ? undefined : { "Content-Type": "application/json" },
      body: json === undefined ? undefined : JSON.stringify(json),
      signal: ctrl.signal,
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "network", "network");
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) {
    let code = "server", message = "";
    try {
      const d = (await res.json()).detail;
      if (d && typeof d === "object") ({ code = code, message = "" } = d as { code?: string; message?: string });
    } catch { /* not JSON */ }
    throw new ApiError(res.status, code, message);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

export function newMessageId(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}
