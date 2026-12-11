import type { NextConfig } from "next";

const apiOrigin = process.env.SELLERPILOT_API_ORIGIN ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  agentRules: false,
  devIndicators: false,
  poweredByHeader: false,
  experimental: { proxyTimeout: 100_000 },
  async rewrites() {
    return [{ source: "/local-api/:path*", destination: `${apiOrigin}/:path*` }];
  },
};

export default config;
