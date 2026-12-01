import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  async rewrites() {
    const apiTarget = (process.env.API_PROXY_TARGET ?? "").trim().replace(/\/+$/, "");
    if (apiTarget && !/^https?:\/\//.test(apiTarget)) {
      throw new Error("API_PROXY_TARGET must start with http:// or https://");
    }
    return apiTarget ? [{ source: "/api/backend/:path*", destination: `${apiTarget}/:path*` }] : [];
  },
};

export default nextConfig;
