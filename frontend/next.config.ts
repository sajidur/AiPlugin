import type { NextConfig } from "next";
const nextConfig: NextConfig = {
  // NEXT_OUTPUT=export: static files the all-in-one Docker image serves from the API itself (root Dockerfile).
  // NEXT_OUTPUT=standalone: the separate dashboard image (frontend/Dockerfile). Unset: `next dev` / `next start`.
  output: process.env.NEXT_OUTPUT === "export" ? "export" : process.env.NEXT_OUTPUT === "standalone" ? "standalone" : undefined,
  env: {
    // An empty value means "same server as the dashboard" (the all-in-one image), so keep it with ??.
    NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8002",
  },
};
export default nextConfig;
