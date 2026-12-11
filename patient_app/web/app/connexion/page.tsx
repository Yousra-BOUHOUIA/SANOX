"use client";

import Link from "next/link";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { d } from "@/lib/i18n";
import { HeaderButton, Screen, Shell, Title } from "@/components/Shell";

/** A returning patient on a phone that does not know them yet: their phone number is enough. */
export default function SignIn() {
  const router = useRouter();
  const [phone, setPhone] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ text: string; unknown: boolean } | null>(null);
  const ready = phone.replace(/\D/g, "").length >= 10;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    setError(null);
    try {
      await api("/account/login", { phone });
      router.replace("/visite");
    } catch (err) {
      const x = err as ApiError;
      setError({ text: x.status === 0 ? d.offline : x.message || d.genericError, unknown: x.status === 404 });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Shell aside={<HeaderButton icon="back" label={d.back} href="/" />}>
      <Screen as="form" onSubmit={submit}
        actions={<button type="submit" className="btn btn-primary" disabled={!ready || busy}>{busy ? <span className="spinner" aria-label={d.loading} /> : d.enter}</button>}>
        <label htmlFor="phone" className="block"><Title size="display">{d.loginTitle}</Title></label>
        <p id="phone-hint" className="t-lead mt-2">{d.loginLead}</p>
        <input id="phone" aria-describedby="phone-hint" className="input mt-7 text-left text-[16px] tracking-wide" dir="ltr"
          type="tel" inputMode="tel" autoComplete="tel" autoFocus placeholder="05 50 12 34 56" value={phone} maxLength={20}
          onChange={(e) => setPhone(e.target.value)} />
        {error && (
          <div role="alert" className="mt-5">
            <p className="t-note text-destructive">{error.text}</p>
            {error.unknown && <Link href="/inscription" className="btn-link mt-2">{d.firstVisit}</Link>}
          </div>
        )}
      </Screen>
    </Shell>
  );
}
