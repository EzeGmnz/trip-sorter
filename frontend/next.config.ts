import type { NextConfig } from "next";

const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";
const developing = process.env.NODE_ENV === "development";

// Next puts small inline scripts in its pages. Everything else has to come from this app.
const policy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${developing ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  `connect-src 'self'${developing ? " ws:" : ""}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const nextConfig: NextConfig = {
  // Only for tests, which build with a backend that isn't there.
  ...(process.env.SORTER_BUILD && { distDir: process.env.SORTER_BUILD, typescript: { tsconfigPath: "e2e/tsconfig.json" } }),
  cacheComponents: true,
  partialPrefetching: true,
  poweredByHeader: false,
  devIndicators: false,
  allowedDevOrigins: ["127.0.0.1", "192.168.*.*", "10.*.*.*", "*.local"],
  // Choosing a folder waits for someone at the Mac, so the usual 30 second limit is too short.
  experimental: { proxyTimeout: 15 * 60 * 1000 },
  headers: () => [
    {
      source: "/:path*",
      headers: [
        { key: "Content-Security-Policy", value: policy },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "DENY" },
        { key: "Referrer-Policy", value: "no-referrer" },
        { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
      ],
    },
  ],
  rewrites: () => [
    { source: "/api/:path*", destination: `${backend}/api/:path*` },
    { source: "/files/:path*", destination: `${backend}/files/:path*` },
  ],
};

export default nextConfig;
