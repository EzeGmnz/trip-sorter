import type { NextConfig } from "next";

const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  poweredByHeader: false,
  devIndicators: false,
  allowedDevOrigins: ["127.0.0.1", "192.168.*.*", "10.*.*.*", "*.local"],
  // Choosing a folder waits for someone at the Mac, so the usual 30 second limit is too short.
  experimental: { proxyTimeout: 15 * 60 * 1000 },
  rewrites: () => [
    { source: "/api/:path*", destination: `${backend}/api/:path*` },
    { source: "/files/:path*", destination: `${backend}/files/:path*` },
  ],
};

export default nextConfig;
