"use client";

export function Logo({ height = 18 }: { height?: number }) {
  // Official wordmark from sanox.app (1444×295).
  // eslint-disable-next-line @next/next/no-img-element
  return <img src="/brand/logo-wordmark.png" alt="SanoX" height={height} width={Math.round(height * 4.895)} style={{ height, width: "auto" }} />;
}

/** The SanoX swan, from the brand icon. Decorative next to the wordmark, so it has no alt text of its own. */
export function Swan({ size = 28, className = "" }: { size?: number; className?: string }) {
  // eslint-disable-next-line @next/next/no-img-element
  const width = Math.round(size * 0.845);  // swan.png is 902×1068
  return <img src="/brand/swan.png" alt="" aria-hidden="true" width={width} height={size} className={`shrink-0 ${className}`} style={{ height: size, width }} />;
}

/** Always one tap from the civil protection (14). Quiet by default: only the number is red. */
export function EmergencyLine({ d }: { d: { emergencyStrip: string; call14: string; civilProtection: string } }) {
  return (
    <p className="flex items-center justify-center gap-2 text-[12.5px] text-muted-foreground">
      <PhoneIcon className="size-3.5 shrink-0 text-destructive" />
      <span>{d.emergencyStrip} <a href="tel:14" className="font-semibold text-destructive underline decoration-destructive/30 underline-offset-4">{d.call14}</a></span>
    </p>
  );
}

export function PhoneIcon({ className = "size-4 shrink-0" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2Z" />
    </svg>
  );
}

function Glyph({ d: path, className = "size-[18px]" }: { d: string; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={`shrink-0 ${className}`} fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={path} /></svg>
  );
}

/** A header control: an icon in a 40px round button, named for screen readers and shown as a tooltip. */
export function HeaderButton({ icon, label, onClick, href }: {
  icon: "logout" | "back" | "home"; label: string; onClick?: () => void; href?: string;
}) {
  const paths = {
    back: "M9 6l6 6-6 6",                                     // RTL: back points right, towards where the reader came from
    logout: "M10 17l-5-5 5-5M5 12h11M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3",
    home: "M4 11l8-7 8 7M6 10v10h12V10",
  };
  const cls = "inline-flex size-10 items-center justify-center rounded-full border border-border bg-card text-foreground shadow-[var(--e1)] transition-colors hover:border-border-strong";
  const glyph = <Glyph d={paths[icon]} className="size-[18px]" />;
  return href
    ? <a href={href} className={cls} aria-label={label} title={label}>{glyph}</a>
    : <button type="button" onClick={onClick} className={cls} aria-label={label} title={label}>{glyph}</button>;
}

/** Page frame: the wordmark on the reading side, one control on the other. */
export function Shell({ children, aside, fill }: { children: React.ReactNode; aside?: React.ReactNode; fill?: boolean }) {
  return (
    <div className={`mx-auto flex w-full max-w-[520px] flex-col ${fill ? "h-[var(--app-h)]" : "min-h-[var(--app-h)]"}`}>
      <header className="flex h-16 shrink-0 items-center justify-between gap-4 px-5 pt-[env(safe-area-inset-top)]">
        <Logo height={17} />
        {aside && <div className="flex items-center text-[12.5px] text-muted-foreground">{aside}</div>}
      </header>
      {children}
    </div>
  );
}

/** A screen: content from the top; actions in a bar that stays at the bottom, where the thumb is. */
export function Screen({ children, actions, as: Tag = "main", onSubmit }: {
  children: React.ReactNode;
  actions?: React.ReactNode;
  as?: "main" | "form";
  onSubmit?: (e: React.FormEvent) => void;
}) {
  return (
    <Tag onSubmit={onSubmit} className="flex flex-1 flex-col px-5 pt-5">
      <div className="flex-1 pb-8">{children}</div>
      {actions && (
        <div className="sticky bottom-0 -mx-5 grid gap-2.5 bg-[linear-gradient(to_top,var(--canvas)_78%,transparent)] px-5 pt-6 pb-[max(20px,env(safe-area-inset-bottom))]">
          {actions}
        </div>
      )}
    </Tag>
  );
}

export function Title({ children, tone, size = "title" }: { children: React.ReactNode; tone?: "urgent"; size?: "display" | "title" }) {
  return <h1 className={`${size === "display" ? "t-display" : "t-title"} ${tone === "urgent" ? "!text-destructive" : ""}`}>{children}</h1>;
}

/** "Go to": points left in RTL, the reading direction. */
export function Chevron() {
  return <Glyph d="M15 6l-6 6 6 6" className="size-4 text-ink-3" />;
}

/** Small line icons used in feature lists. */
export function FeatureIcon({ name }: { name: "choose" | "doctor" | "shield" | "clock" | "file" }) {
  const p = {
    choose: "M9 11l3 3 8-8M20 12v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9",
    doctor: "M16 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M14 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0zM19 8v6M16 11h6",
    shield: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z",
    clock: "M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z",
    file: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13h6M9 17h4",
  }[name];
  return (
    <span className="flex size-9 shrink-0 items-center justify-center rounded-[10px] bg-primary-soft text-primary">
      <Glyph d={p} className="size-[18px]" />
    </span>
  );
}

/** Where the patient is in a sequence: section name, "2 / 4" and a thin progress bar. */
export function StepHeader({ section, at, total }: { section: string; at: number; total: number }) {
  return (
    <div className="mb-6">
      <div className="mb-2.5 flex items-baseline justify-between text-[12px] font-medium">
        <span className="text-primary">{section}</span>
        <bdi dir="ltr" className="tabular-nums text-muted-foreground">{at} / {total}</bdi>
      </div>
      <div className="progress" role="progressbar" aria-label={section} aria-valuemin={1} aria-valuemax={total} aria-valuenow={at}>
        <div style={{ width: `${(at / total) * 100}%` }} />
      </div>
    </div>
  );
}

/** A step marker above a title: "section · 2 / 4". */
export function Overline({ children }: { children: React.ReactNode }) {
  return <p className="t-eyebrow mb-2">{children}</p>;
}

/** Short statements in one card, separated by dividers. */
export function Lines({ items }: { items: string[] }) {
  return (
    <ul className="card mt-6 divide-y divide-border px-4">
      {items.map((p, i) => <li key={i} className="t-body py-3.5">{p}</li>)}
    </ul>
  );
}

export function Notice({ tone, title, children, action }: {
  tone?: "urgent";
  title: string;
  children?: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <Screen actions={action}>
      <Title tone={tone}>{title}</Title>
      <div className="t-lead mt-3 grid gap-3">{children}</div>
    </Screen>
  );
}

export function Spinner({ label }: { label: string }) {
  return (
    <div role="status" className="flex flex-1 flex-col items-center justify-center gap-5 px-8 text-center">
      <Swan size={36} className="breathe" />
      <span className="t-note">{label}</span>
    </div>
  );
}
