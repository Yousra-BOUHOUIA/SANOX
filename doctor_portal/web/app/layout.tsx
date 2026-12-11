import type { Metadata } from "next";
import { IBM_Plex_Sans_Arabic } from "next/font/google";
import "./globals.css";

// Same family as the patient app (docs/DESIGN.md): the Latin of IBM Plex Sans Arabic for French, its Arabic for patients' words.
const plex = IBM_Plex_Sans_Arabic({
  subsets: ["latin", "arabic"],
  weight: ["400", "500", "600"],
  variable: "--font-readex",
  display: "swap",
});

export const metadata: Metadata = {
  title: { default: "SanoX · Espace médecin", template: "%s · SanoX" },
  robots: { index: false, follow: false },
  icons: { icon: "/brand/icon.png" },
};

// Applied before first paint so a doctor who chose the dark theme never sees a white flash.
const themeScript = `try{if(localStorage.getItem("sanox-theme")==="dark")document.documentElement.classList.add("dark")}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr" className={plex.variable} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
