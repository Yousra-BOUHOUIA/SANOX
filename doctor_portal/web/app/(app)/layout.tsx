"use client";

import { DoctorProvider } from "@/components/DoctorContext";
import { TopBar } from "@/components/TopBar";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <DoctorProvider>
      <TopBar />
      {children}
    </DoctorProvider>
  );
}
