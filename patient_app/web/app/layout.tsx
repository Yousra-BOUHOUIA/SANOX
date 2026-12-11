import type { Metadata, Viewport } from "next";
import { IBM_Plex_Sans_Arabic } from "next/font/google";
import { PhoneFrame } from "@/components/PhoneFrame";
import "./globals.css";

// IBM Plex Sans Arabic: MSA UI, with Latin for brand/medical terms. Hierarchy from size and weight.
const plex = IBM_Plex_Sans_Arabic({ subsets: ["arabic", "latin"], weight: ["400", "500", "600"], variable: "--font-text", display: "swap" });

export const metadata: Metadata = {
  title: { default: "SanoX · قبل الاستشارة", template: "%s · SanoX" },
  robots: { index: false, follow: false },
  icons: { icon: "/brand/icon.png" },
};

// No maximum-scale: patients must be able to zoom.
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#f7f6f3", viewportFit: "cover" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ar" dir="rtl" className={plex.variable}>
      <body>
        <PhoneFrame>{children}</PhoneFrame>
      </body>
    </html>
  );
}
