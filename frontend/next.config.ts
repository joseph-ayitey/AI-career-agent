import type { NextConfig } from "next";

// The browser only ever talks to this app. /api/* is proxied to FastAPI, so the
// session cookie is first-party and we need no CORS setup.
const API_URL = process.env.API_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_URL}/:path*` }];
  },
};

export default nextConfig;
