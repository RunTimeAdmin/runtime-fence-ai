import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // These pages showed sample data. /agents has the real list and a working kill button.
  redirects: async () => ['/dashboard', '/dashboard/runtime'].map(source => ({ source, destination: '/agents', permanent: false })),
};

export default nextConfig;
