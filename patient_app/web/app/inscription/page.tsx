"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { d } from "@/lib/i18n";
import { FeatureIcon, HeaderButton, Screen, Shell, StepHeader, Title } from "@/components/Shell";

const THIS_YEAR = new Date().getFullYear();
const pad = (n: number) => String(n).padStart(2, "0");
const STEPS = ["name", "sex", "dob", "phone"] as const;
type StepKey = (typeof STEPS)[number];

/**
 * First visit: the patient creates their medical file. It starts with who they are, one question per screen, and
 * runs straight on into the medical questions (/dossier). Nothing here asks for a password or a code.
 */
export default function SignUp() {
  const router = useRouter();
  const [at, setAt] = useState(-1);                      // -1: the explanation screen
  const [name, setName] = useState("");
  const [sex, setSex] = useState<"female" | "male" | "">("");
  const [dob, setDob] = useState({ d: "", m: "", y: "" });
  const [phone, setPhone] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const step: StepKey | null = at >= 0 ? STEPS[at] : null;
  const ready: Record<StepKey, boolean> = {
    name: name.trim().split(/\s+/).length >= 2,
    sex: !!sex,
    dob: !!(dob.d && dob.m && dob.y),
    phone: phone.replace(/\D/g, "").length >= 10,
  };

  async function next(e: React.FormEvent) {
    e.preventDefault();
    if (!step || !ready[step] || busy) return;
    setError(null);
    if (at < STEPS.length - 1) return setAt(at + 1);
    setBusy(true);
    try {
      await api("/account/register", {
        full_name: name, sex, phone, date_of_birth: `${dob.y}-${pad(Number(dob.m))}-${pad(Number(dob.d))}`,
      });
      router.replace("/dossier?from=signup");             // straight on into the medical part
    } catch (err) {
      const x = err as ApiError;
      setError(x.status === 0 ? d.offline : x.message || d.genericError);
      if (x.message && /الاسم/.test(x.message)) setAt(0);
    } finally {
      setBusy(false);
    }
  }

  if (!step) {
    return (
      <Shell aside={<HeaderButton icon="back" label={d.back} href="/" />}>
        <Screen actions={<button type="button" className="btn btn-primary" onClick={() => setAt(0)}>{d.profileStart}</button>}>
          <Title size="display">{d.createTitle}</Title>
          <p className="t-lead mt-3">{d.createLead}</p>
          <ul className="mt-8 grid gap-4">
            {d.createPoints.map((p, i) => (
              <li key={p} className="flex items-center gap-3.5">
                <FeatureIcon name={(["clock", "choose", "file"] as const)[i % 3]} />
                <span className="t-body">{p}</span>
              </li>
            ))}
          </ul>
        </Screen>
      </Shell>
    );
  }

  return (
    <Shell aside={<HeaderButton icon="back" label={d.back} onClick={() => { setError(null); setAt(at - 1); }} />}>
      <Screen as="form" onSubmit={next}
        actions={<button type="submit" className="btn btn-primary" disabled={!ready[step] || busy}>{busy ? <span className="spinner" aria-label={d.loading} /> : d.next}</button>}>
        <StepHeader section={d.identityPart} at={at + 1} total={STEPS.length} />
        {step === "name" && (
          <>
            <label htmlFor="name" className="block"><Title>{d.nameQ}</Title></label>
            <p id="name-hint" className="t-note mt-2">{d.nameHint}</p>
            <input id="name" aria-describedby="name-hint" className="input mt-6" dir="auto" autoComplete="name" autoFocus
              placeholder={d.fullName} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
          </>
        )}
        {step === "sex" && (
          <fieldset>
            <legend><Title>{d.sexQ}</Title></legend>
            <p className="t-note mt-2">{d.sexHint}</p>
            <div className="mt-6 grid grid-cols-2 gap-2.5">
              {(["female", "male"] as const).map((v) => (
                <label key={v} className="choice">
                  <input type="radio" name="sex" checked={sex === v} onChange={() => setSex(v)} />
                  {v === "female" ? d.female : d.male}
                </label>
              ))}
            </div>
          </fieldset>
        )}
        {step === "dob" && (
          <fieldset>
            <legend><Title>{d.dobQ}</Title></legend>
            <p className="t-note mt-2">{d.birthHint}</p>
            <div dir="ltr" className="mt-6 grid grid-cols-[1fr_1fr_1.4fr] gap-2.5">
              <select aria-label={d.day} className="input" value={dob.d} onChange={(e) => setDob({ ...dob, d: e.target.value })}>
                <option value="">{d.day}</option>
                {Array.from({ length: 31 }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
              <select aria-label={d.month} className="input" value={dob.m} onChange={(e) => setDob({ ...dob, m: e.target.value })}>
                <option value="">{d.month}</option>
                {Array.from({ length: 12 }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{pad(n)}</option>)}
              </select>
              <select aria-label={d.year} className="input" value={dob.y} onChange={(e) => setDob({ ...dob, y: e.target.value })}>
                <option value="">{d.year}</option>
                {Array.from({ length: 110 }, (_, i) => THIS_YEAR - i).map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </div>
          </fieldset>
        )}
        {step === "phone" && (
          <>
            <label htmlFor="phone" className="block"><Title>{d.phoneQ}</Title></label>
            <p id="phone-hint" className="t-note mt-2">{d.phoneHint}</p>
            <input id="phone" aria-describedby="phone-hint" className="input mt-7 text-left text-[16px] tracking-wide" dir="ltr"
              type="tel" inputMode="tel" autoComplete="tel" autoFocus placeholder="05 50 12 34 56" value={phone} maxLength={20}
              onChange={(e) => setPhone(e.target.value)} />
          </>
        )}
        {error && <p role="alert" className="t-note mt-5 text-destructive">{error}</p>}
      </Screen>
    </Shell>
  );
}
