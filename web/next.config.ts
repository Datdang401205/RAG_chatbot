import type { NextConfig } from "next";

const apiTarget = (process.env.API_PROXY_TARGET ?? process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  async rewrites() {
    return apiTarget ? [{ source: "/api/backend/:path*", destination: `${apiTarget}/:path*` }] : [];
  },
};

export default nextConfig;
