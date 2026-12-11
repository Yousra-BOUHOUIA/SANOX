"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { ReportResponse } from "@/lib/types";
import { Brief, SignedVersion } from "@/components/brief/Brief";
import { PatientWords } from "@/components/brief/PatientWords";

type Snapshot = Parameters<typeof SignedVersion>[0]["snapshot"];

function BriefPage() {
  const { id } = useParams<{ id: string }>();
  const version = useSearchParams().get("v");
  const [data, setData] = useState<ReportResponse | null>(null);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refreshVersions = () =>
    api<ReportResponse>(`/reports/${encodeURIComponent(decodeURIComponent(id))}`)
      .then((d) => setData((cur) => (cur ? { ...cur, versions: d.versions } : d)))
      .catch(() => undefined);

  useEffect(() => {
    setData(null);
    setSnapshot(null);
    const rid = encodeURIComponent(decodeURIComponent(id));
    Promise.all([
      api<ReportResponse>(`/reports/${rid}`),
      version ? api<Snapshot>(`/reports/${rid}/versions/${Number(version)}`) : Promise.resolve(null),
    ])
      .then(([d, s]) => { setData(d); setSnapshot(s); })
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, [id, version]);

  if (error) {
    return (
      <main className="mx-auto max-w-[760px] px-6 py-16 text-center">
        <p className="font-semibold">{error}</p>
        <Link href="/" className="btn mt-5">Retour aux patients</Link>
      </main>
    );
  }
  if (!data) return <main className="mx-auto mt-14 h-96 max-w-[760px] rounded-card bg-muted/50" aria-busy="true" />;

  return (
    <>
      <title>{`${data.ticket} · Brief`}</title>
      {snapshot ? <SignedVersion data={data} snapshot={snapshot} /> : <Brief key={data.report.record_id} data={data} onSigned={refreshVersions} />}
      <PatientWords recordId={data.report.record_id} />
    </>
  );
}

export default function Page() {
  return (
    <Suspense>
      <BriefPage />
    </Suspense>
  );
}
