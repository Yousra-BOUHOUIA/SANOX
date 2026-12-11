"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { Wordmark } from "@/components/Wordmark";

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/auth/login", { method: "POST", json: { email, password } });
      const next = params.get("next");
      router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : "/");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Connexion impossible. Vérifiez votre réseau.");
      setBusy(false);
    }
  }

  return (
    <main className="grid min-h-dvh place-items-center p-6">
      <div className="w-full max-w-[380px]">
        <form onSubmit={submit} className="panel p-8 shadow-[var(--e2)]" noValidate>
          <Wordmark height={24} />
          <h1 className="t-title mt-7">Espace médecin</h1>
          <p className="mt-1 mb-6 text-[13.5px] text-muted-foreground">Connectez-vous pour voir vos patients du jour.</p>

          <label className="mb-4 grid gap-1.5 text-[13px] font-medium">
            Adresse e-mail
            <input className="input font-normal" type="email" autoComplete="username" required
              value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label className="mb-2 grid gap-1.5 text-[13px] font-medium">
            Mot de passe
            <input className="input font-normal" type="password" autoComplete="current-password" required
              value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>

          {error && <p role="alert" className="mt-3 text-[13.5px] text-destructive">{error}</p>}

          <button type="submit" className="btn btn-primary mt-6 w-full" disabled={busy || !email || !password}>
            {busy ? "Connexion…" : "Se connecter"}
          </button>
        </form>
        <p className="mt-5 text-center text-[12.5px] text-muted-foreground">
          Les comptes sont créés par la clinique. Mot de passe oublié : contactez l&apos;administrateur.
        </p>
      </div>
    </main>
  );
}

export default function LoginPage() {
  return (
    <Suspense>
      <LoginForm />
    </Suspense>
  );
}
