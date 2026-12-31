import type { NextConfig } from "next";
const nextConfig: NextConfig = {
  // The Docker image runs the self-contained server (NEXT_OUTPUT=standalone); `next start` is unchanged locally.
  output: process.env.NEXT_OUTPUT === "standalone" ? "standalone" : undefined,
  env: {
    NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL || "http://localhost:8002",
  },
};
export default nextConfig;
