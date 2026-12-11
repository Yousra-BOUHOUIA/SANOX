import type { NextConfig } from "next";

const api = process.env.SANOX_API_URL ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  // The browser only talks to this origin; /api is forwarded to the FastAPI service so the session cookie stays first-party.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${api}/api/:path*` }];
  },
};

export default config;
