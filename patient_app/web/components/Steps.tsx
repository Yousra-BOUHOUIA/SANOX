"use client";

import { useState } from "react";
import type { Dict } from "@/lib/i18n";
import type { SessionView } from "@/lib/types";
import { FeatureIcon, Lines, Screen, Title } from "./Shell";

type Act = (path: string, body: unknown) => Promise<void>;

export function Welcome({ d, onStart }: { d: Dict; onStart: () => void }) {
  return (
    <Screen actions={
      <>
        <button type="button" className="btn btn-primary" onClick={onStart}>{d.start}</button>
        <p className="pt-1 text-center text-[12.5px] text-muted-foreground">
          {d.emergency} <a href="tel:14" className="font-semibold whitespace-nowrap text-destructive underline decoration-destructive/30 underline-offset-4">{d.call14}</a> {d.orReception}
        </p>
      </>
    }>
      <Title size="display">{d.hello}</Title>
      <p className="t-lead mt-3">{d.welcomeLead}</p>
      <Lines items={d.welcomePoints} />
    </Screen>
  );
}

export function Consent({ s, d, act, busy }: { s: SessionView; d: Dict; act: Act; busy: boolean }) {
  const answer = (accept: boolean) => act("/session/consent", { accept, version: s.consent_version });
  return (
    <Screen actions={
      <>
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => answer(true)}>{d.consentAccept}</button>
        <button type="button" className="btn" disabled={busy} onClick={() => answer(false)}>{d.consentDecline}</button>
      </>
    }>
      <div className="mb-5"><FeatureIcon name="shield" /></div>
      <Title>{d.consentTitle}</Title>
      <Lines items={d.consentItems} />
    </Screen>
  );
}

export function Identity({ s, d, act, busy, error }: { s: SessionView; d: Dict; act: Act; busy: boolean; error: string | null }) {
  const id = s.identity!;
  if (id.needs.length) return <IdentityForm needs={id.needs} d={d} act={act} busy={busy} error={error} />;
  return (
    <Screen actions={
      <>
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => act("/session/identity", { confirm: true })}>{d.itsMe}</button>
        <button type="button" className="btn" disabled={busy} onClick={() => act("/session/identity", { not_me: true })}>{d.notMe}</button>
      </>
    }>
      <Title>{d.isItYou}</Title>
      <dl className="card mt-7 divide-y divide-border overflow-hidden px-4">
        {id.first_name && <Row label={d.firstName} value={id.first_name} />}
        {id.age != null && <Row label={d.ageShort} value={d.years(id.age)} />}
      </dl>
    </Screen>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-4">
      <dt className="text-[13px] text-muted-foreground">{label}</dt>
      <dd className="text-[15px] font-medium"><bdi>{value}</bdi></dd>
    </div>
  );
}

function IdentityForm({ needs, d, act, busy, error }: { needs: string[]; d: Dict; act: Act; busy: boolean; error: string | null }) {
  const [form, setForm] = useState({ full_name: "", sex: "", age: "", cycle: "", menopause: "", pregnancy: "" });
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });
  const female = needs.includes("female_profile") || form.sex === "female";

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = {};
    if (needs.includes("full_name")) body.full_name = form.full_name;
    if (needs.includes("sex")) body.sex = form.sex;
    if (needs.includes("age")) body.age = form.age === "" ? null : Number(form.age);
    if (female) body.female_profile = { cycle: form.cycle, menopause: form.menopause === "" ? null : form.menopause === "yes", pregnancy: form.pregnancy };
    act("/session/identity", body);
  }

  const radios = (name: keyof typeof form, legend: string, opts: [string, string][]) => (
    <fieldset>
      <legend className="label">{legend}</legend>
      <div className="mt-2 grid grid-cols-2 gap-2">
        {opts.map(([v, label]) => (
          <label key={v} className="choice">
            <input type="radio" name={name} value={v} checked={form[name] === v} onChange={set(name)} required />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  );

  return (
    <Screen as="form" onSubmit={submit} actions={
      <>
        {error && <p role="alert" className="text-[13px] text-destructive">{error}</p>}
        <button type="submit" className="btn btn-primary" disabled={busy}>{d.continue}</button>
      </>
    }>
      <Title>{d.aboutYou}</Title>
      <p className="t-lead mt-2">{d.aboutYouLead}</p>
      <div className="mt-7 grid gap-6">
        {needs.includes("full_name") && (
          <label className="grid gap-2"><span className="label">{d.fullName}</span>
            <input className="input" value={form.full_name} onChange={set("full_name")} autoComplete="name" required minLength={2} dir="auto" />
          </label>
        )}
        {needs.includes("sex") && radios("sex", d.sex, [["female", d.female], ["male", d.male]])}
        {needs.includes("age") && (
          <label className="grid gap-2"><span className="label">{d.age}</span>
            <input className="input max-w-32" value={form.age} onChange={set("age")} inputMode="numeric" pattern="[0-9]*" maxLength={3} required />
          </label>
        )}
        {female && (
          <>
            {radios("cycle", d.cycle, Object.entries(d.cycleOpts))}
            {radios("menopause", d.menopause, [["yes", d.yes], ["no", d.no]])}
            {radios("pregnancy", d.pregnancy, Object.entries(d.pregnancyOpts))}
          </>
        )}
      </div>
    </Screen>
  );
}
