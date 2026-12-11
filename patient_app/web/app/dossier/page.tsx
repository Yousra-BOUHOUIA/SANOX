"use client";

import Link from "next/link";
import { Suspense, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { d } from "@/lib/i18n";
import type { Account, ProfileStep } from "@/lib/types";
import { OptionList } from "@/components/Form";
import { FeatureIcon, HeaderButton, Screen, Shell, Spinner, StepHeader, Title } from "@/components/Shell";

const NONE = "none";
const OTHER = "__other";

/** What the patient answered, in their own words, for the review list. */
function summary(step: ProfileStep): string {
  if (!step.answer) return d.notAnswered;
  const labels = step.answer.choices.map((c) => (c === NONE ? step.none_label : step.options.find((o) => o.value === c)?.label))
    .filter(Boolean) as string[];
  if (step.answer.other) labels.push(step.answer.other);
  return labels.join("، ") || d.notAnswered;
}

function Profile() {
  const router = useRouter();
  const params = useSearchParams();
  const only = params.get("step");                     // editing one answer from the review list
  const fromSignup = params.get("from") === "signup";  // sign-up already explained what comes next
  const [acc, setAcc] = useState<Account | null>(null);
  const [index, setIndex] = useState<number | null>(null);
  const [intro, setIntro] = useState(false);

  useEffect(() => {
    api<Account>("/account").then((a) => {
      setAcc(a);
      if (only) return setIndex(Math.max(0, a.steps.findIndex((s) => s.key === only)));
      const first = a.steps.findIndex((s) => !s.answered);
      setIntro(!fromSignup && a.steps.every((s) => !s.answered));
      setIndex(first);                                   // -1: everything answered, show the review
    }).catch((e) => { if ((e as ApiError).status === 401) router.replace("/"); });
  }, [only, fromSignup, router]);

  if (!acc || index === null) return <Shell><Spinner label={d.loading} /></Shell>;

  if (intro) {
    return (
      <Shell aside={<HeaderButton icon="home" label={d.toHome} href="/visite" />}>
        <Screen actions={<button type="button" className="btn btn-primary" onClick={() => setIntro(false)}>{d.profileStart}</button>}>
          <div className="mb-5"><FeatureIcon name="file" /></div>
          <Title size="display">{d.profileIntroTitle}</Title>
          <p className="t-lead mt-3">{d.profileIntroBody}</p>
        </Screen>
      </Shell>
    );
  }

  if (index < 0) return <Review acc={acc} />;

  const step = acc.steps[index];
  const done = (next: Account) => {
    setAcc(next);
    if (only) return router.replace("/dossier");
    const after = next.steps.findIndex((s, i) => i > index && !s.answered);
    if (after < 0) router.replace("/visite");
    else setIndex(after);
  };

  return (
    <Shell aside={index > 0 && !only
      ? <HeaderButton icon="back" label={d.back} onClick={() => setIndex(index - 1)} />
      : <HeaderButton icon="home" label={d.toHome} href={only ? "/dossier" : "/visite"} />}>
      <Step key={step.key} step={step} onDone={done} at={index + 1} total={acc.steps.length} />
    </Shell>
  );
}

function Step({ step, onDone, at, total }: { step: ProfileStep; onDone: (a: Account) => void; at: number; total: number }) {
  const before = step.answer ?? null;
  const [selected, setSelected] = useState<string[]>(() => [...(before?.choices ?? []), ...(before?.other ? [OTHER] : [])]);
  const [other, setOther] = useState(before?.other ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const options = useMemo(() => [
    ...step.options,
    ...(step.other ? [{ value: OTHER, label: step.count ? d.otherCount : d.other }] : []),
    ...(step.none_label ? [{ value: NONE, label: step.none_label }] : []),
  ], [step]);

  function toggle(v: string) {
    if (v === NONE) return setSelected(["none"]);
    if (!step.multi) return setSelected([v]);
    setSelected((cur) => {
      const rest = cur.filter((x) => x !== NONE);
      return rest.includes(v) ? rest.filter((x) => x !== v) : [...rest, v];
    });
  }

  const wantsOther = selected.includes(OTHER);
  const ready = selected.length > 0 && (!wantsOther || other.trim().length > 0);

  async function send(skip: boolean) {
    setBusy(true);
    setError(null);
    try {
      const body = skip ? { skip: true } : { choices: selected.filter((s) => s !== OTHER), other: wantsOther ? other.trim() : null };
      onDone(await api<Account>(`/account/profile/${step.key}`, body, 25000, "PUT"));
    } catch (e) {
      const err = e as ApiError;
      setError(err.status === 0 ? d.offline : err.message || d.genericError);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Screen as="form" onSubmit={(e) => { e.preventDefault(); if (ready) send(false); }}
      actions={<>
        <button type="submit" className="btn btn-primary" disabled={!ready || busy}>{busy ? <span className="spinner" aria-label={d.loading} /> : d.next}</button>
        <button type="button" className="btn-quiet" disabled={busy} onClick={() => send(true)}>{d.skipStep}</button>
      </>}>
      <StepHeader section={d.medicalPart} at={at} total={total} />
      <Title>{step.title}</Title>
      {(step.hint || step.multi) && <p className="t-note mt-2">{step.hint ?? d.pickHint}</p>}
      <div className="mt-6">
        <OptionList name={step.key} options={options} multi={step.multi} selected={selected} onToggle={toggle} />
      </div>
      {wantsOther && step.count && (
        <input className="input mt-3 w-32 text-center text-[16px]" dir="ltr" inputMode="numeric" autoFocus maxLength={2}
          placeholder={d.countPlaceholder} value={other} aria-label={d.countPlaceholder}
          onChange={(e) => setOther(e.target.value.replace(/\D/g, ""))} />
      )}
      {wantsOther && !step.count && (
        <textarea className="input mt-3 min-h-24 py-3" dir="auto" autoFocus maxLength={300} placeholder={d.otherPlaceholder}
          value={other} onChange={(e) => setOther(e.target.value)} aria-label={d.other} />
      )}
      {error && <p role="alert" className="t-note mt-4 text-destructive">{error}</p>}
    </Screen>
  );
}

function Review({ acc }: { acc: Account }) {
  return (
    <Shell aside={<HeaderButton icon="home" label={d.toHome} href="/visite" />}>
      <Screen actions={<Link href="/visite" className="btn btn-primary">{d.allGood}</Link>}>
        <Title size="display">{d.profileTitle}</Title>
        <p className="t-lead mt-1">{acc.full_name}{acc.age != null ? ` · ${d.years(acc.age)}` : ""}</p>
        <dl className="card mt-6 divide-y divide-border overflow-hidden px-4">
          {acc.steps.map((s) => (
            <div key={s.key} className="flex items-start justify-between gap-4 py-4">
              <div className="min-w-0">
                <dt className="t-note">{s.title}</dt>
                <dd className={`mt-0.5 text-[14.5px] leading-[1.7] ${s.answer ? "text-foreground" : "text-ink-3"}`}><bdi dir="auto">{summary(s)}</bdi></dd>
              </div>
              <Link href={`/dossier?step=${s.key}`} className="shrink-0 rounded-[8px] px-2.5 py-1.5 text-[13px] font-medium text-primary hover:bg-primary-soft">{d.change}</Link>
            </div>
          ))}
        </dl>
      </Screen>
    </Shell>
  );
}

export default function ProfilePage() {
  return <Suspense fallback={<Shell><Spinner label={d.loading} /></Shell>}><Profile /></Suspense>;
}
