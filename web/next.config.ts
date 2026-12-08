import type { NextConfig } from "next";

// Where the Strap backend (FastAPI) listens. The browser never calls it directly:
// every request to /api/... is proxied there, so the page talks to one origin.
// Rewrites are read when the server starts (and baked in at `next build`), so set
// STRAP_API_URL before running either.
const API_URL = process.env.STRAP_API_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  // Stop `next dev` from writing an AGENTS.md file into this folder.
  agentRules: false,
  experimental: { agentUpgrade: false },
  // No Next.js badge in the corner of the page during `next dev`.
  devIndicators: false,
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_URL}/:path*` }];
  },
};

export default nextConfig;
