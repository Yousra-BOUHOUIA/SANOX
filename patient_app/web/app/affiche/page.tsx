"use client";

import QRCode from "qrcode";
import { useEffect, useState } from "react";
import { d } from "@/lib/i18n";
import { Logo, Swan } from "@/components/Shell";

/** The one code on the waiting-room wall, to print. It only opens SanoX; it identifies nobody. */
export default function Poster() {
  const [svg, setSvg] = useState("");
  useEffect(() => {
    QRCode.toString(window.location.origin + "/", { type: "svg", margin: 0, errorCorrectionLevel: "M", color: { dark: "#332867" } })
      .then(setSvg);
  }, []);
  return (
    <main className="mx-auto flex min-h-dvh max-w-[520px] flex-col items-center justify-center gap-7 px-8 py-12 text-center">
      <Logo height={26} />
      <h1 className="t-display !text-[26px]">{d.posterTitle}</h1>
      <div className="w-full max-w-[300px] rounded-[16px] border border-border bg-card p-6 shadow-[var(--e1)]" aria-label="QR"
        dangerouslySetInnerHTML={{ __html: svg }} />
      <p className="text-[16px] leading-[1.9]">{d.posterLead}</p>
      <p dir="ltr" lang="fr" className="text-[15px] text-muted-foreground">{d.posterFr}</p>
      <div className="flex items-center gap-2 text-[12px] text-muted-foreground"><Swan size={18} /> {d.emergencyStrip} <b>14</b></div>
    </main>
  );
}
