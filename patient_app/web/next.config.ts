import type { NextConfig } from "next";

const api = process.env.SANOX_PATIENT_API_URL ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  // The dev badge sits on the send button in the right-to-left layout.
  devIndicators: false,
  // The phone only talks to this origin; /api is forwarded to the FastAPI service so the session cookie stays first-party.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${api}/api/:path*` }];
  },
  async headers() {
    return [{
      source: "/:path*",
      headers: [
        { key: "Referrer-Policy", value: "no-referrer" },          // the QR token in /q/... never leaks to other sites
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "DENY" },
      ],
    }];
  },
};

export default config;
