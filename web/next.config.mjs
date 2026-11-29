const upstream = process.env.API_INTERNAL_URL || "http://127.0.0.1:8000";
export default {
  output: "standalone",
  poweredByHeader: false,
  devIndicators: false,
  allowedDevOrigins: ["*.e2b.app"],
  experimental: { cpus: 1 },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${upstream}/api/:path*` }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), geolocation=()" },
        ],
      },
    ];
  },
};
