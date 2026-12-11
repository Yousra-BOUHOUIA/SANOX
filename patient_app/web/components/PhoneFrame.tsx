"use client";

import { usePathname } from "next/navigation";

/**
 * On a wide screen, show the patient journey inside a phone bezel (how it is used in clinic).
 * On a real phone, or on the waiting-room poster, no chrome — full bleed.
 */
export function PhoneFrame({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  if (path?.startsWith("/affiche")) return <>{children}</>;

  return (
    <div className="phone-stage">
      <div className="phone-device">
        <div className="phone-bezel">
          <div className="phone-island" aria-hidden="true" />
          <div className="phone-screen">{children}</div>
          <div className="phone-bar" aria-hidden="true" />
        </div>
      </div>
    </div>
  );
}
