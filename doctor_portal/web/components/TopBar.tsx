"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { Icon } from "./Icon";
import { Wordmark } from "./Wordmark";
import { useDoctor } from "./DoctorContext";

const NAV = [
  { href: "/", label: "Aujourd'hui", match: (p: string) => p === "/" },
  { href: "/consultations", label: "Consultations", match: (p: string) => p.startsWith("/consultations") },
  { href: "/patients", label: "Patients", match: (p: string) => p.startsWith("/patients") },
];

export function TopBar() {
  const { me } = useDoctor();
  const path = usePathname();
  const [dark, setDark] = useState(false);

  useEffect(() => setDark(document.documentElement.classList.contains("dark")), []);

  function toggleTheme() {
    const next = !dark;
    document.documentElement.classList.toggle("dark", next);
    localStorage.setItem("sanox-theme", next ? "dark" : "light");
    setDark(next);
  }

  async function logout() {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    location.assign("/login");
  }

  return (
    <header className="sticky top-0 z-20 flex h-16 items-center gap-8 border-b border-border bg-background/95 px-6 max-md:gap-4 max-md:px-4 max-sm:gap-2 max-sm:px-3">
      <Wordmark />
      <nav aria-label="Navigation principale" className="flex min-w-0 gap-1 overflow-x-auto">
        {NAV.map((item) => {
          const active = item.match(path);
          return (
            <Link key={item.href} href={item.href} aria-current={active ? "page" : undefined}
              className={`flex h-10 shrink-0 items-center rounded-[10px] px-3.5 text-[14.5px] font-medium transition-colors max-sm:px-2.5 max-sm:text-[13.5px] ${
                active ? "bg-nav font-semibold text-nav-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground"}`}>
              {item.label}
            </Link>
          );
        })}
      </nav>
      <AccountMenu name={me.name} specialty={me.specialty_label} dark={dark} onTheme={toggleTheme} onLogout={logout}
        active={path.startsWith("/profil")} />
    </header>
  );
}

function initials(name: string) {
  const parts = name.replace(/^Dr\.?\s+/i, "").split(/\s+/).filter(Boolean);
  return (parts[0]?.[0] ?? "") + (parts.length > 1 ? parts[parts.length - 1][0] : "");
}

/** The doctor's account: one button with who is signed in, opening their profile, the theme and sign-out. */
function AccountMenu({ name, specialty, dark, active, onTheme, onLogout }: {
  name: string; specialty: string; dark: boolean; active: boolean; onTheme: () => void; onLogout: () => void;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [open]);

  const item = "flex h-10 w-full items-center gap-2.5 rounded-lg px-3 text-left text-[13.5px] text-foreground hover:bg-muted";
  return (
    <div ref={box} className="relative ml-auto shrink-0">
      <button type="button" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}
        className={`flex h-11 items-center gap-3 rounded-full border py-1 pl-1 pr-3 transition-colors hover:bg-muted max-sm:pr-1 ${
          active ? "border-primary/40 bg-nav" : "border-border"}`}>
        <span aria-hidden="true" className="flex size-9 items-center justify-center rounded-full bg-primary text-[13.5px] font-semibold uppercase text-primary-foreground">
          {initials(name)}
        </span>
        <span className="grid text-left leading-tight max-sm:hidden">
          <span className="text-[13.5px] font-semibold">{name}</span>
          <span className="text-[12.5px] text-muted-foreground">{specialty}</span>
        </span>
        <Icon name="chevronDown" className="size-4 text-muted-foreground max-sm:hidden" />
      </button>
      {open && (
        <div role="menu" className="absolute right-0 top-[calc(100%+8px)] z-30 w-64 rounded-card border border-border bg-card p-1.5 shadow-lg">
          <div className="px-3 pb-2 pt-1.5">
            <p className="text-[13.5px] font-semibold">{name}</p>
            <p className="text-[12.5px] text-muted-foreground">{specialty}</p>
          </div>
          <div className="my-1 h-px bg-border" />
          <Link role="menuitem" href="/profil" className={item} onClick={() => setOpen(false)}>
            <Icon name="user" className="size-4" />Mon profil
          </Link>
          <button role="menuitem" type="button" className={item} onClick={() => { onTheme(); setOpen(false); }}>
            <Icon name={dark ? "sun" : "moon"} className="size-4" />{dark ? "Thème clair" : "Thème sombre"}
          </button>
          <div className="my-1 h-px bg-border" />
          <button role="menuitem" type="button" className={`${item} text-destructive`} onClick={onLogout}>
            <Icon name="logout" className="size-4" />Se déconnecter
          </button>
        </div>
      )}
    </div>
  );
}
