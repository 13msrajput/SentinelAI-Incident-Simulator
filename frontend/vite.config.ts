import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";
import { defineConfig } from "vitest/config";
import { loadEnv } from "vite";

export default defineConfig(({ mode, command, isPreview }) => {
  const api = process.env.VITE_API_BASE || "/api/v1";
  const hosted = api !== "/api/v1";
  if (
    hosted &&
    !/^https:\/\/[a-z0-9][a-z0-9-]*\.onrender\.com\/api\/v1$/.test(api)
  )
    throw new Error("Invalid deployment API");
  const issuer =
    mode === "e2e"
      ? "https://identity.invalid/auth/v1"
      : hosted
        ? process.env.AUTH_ISSUER
        : loadEnv(mode, "..", "AUTH_ISSUER").AUTH_ISSUER;
  const upstream =
    issuer &&
    (/^https:\/\/[a-z0-9-]+\.supabase\.co\/auth\/v1$/.test(issuer) ||
      mode === "e2e")
      ? new URL(issuer).origin
      : "";
  if (hosted && !upstream) throw new Error("Missing deployment issuer");
  const dev = command === "serve" && !isPreview;
  const policy = [
    "default-src 'self'",
    "base-uri 'none'",
    "object-src 'none'",
    "form-action 'none'",
    "script-src 'self'" + (dev ? " 'unsafe-inline'" : ""),
    "style-src 'self'" + (dev ? " 'unsafe-inline'" : ""),
    "connect-src 'self' " +
      upstream +
      (hosted ? " " + new URL(api).origin : "") +
      (dev ? " ws://127.0.0.1:" + (mode === "e2e" ? "5181" : "5173") : ""),
  ].join("; ");
  const headers = {
    "Content-Security-Policy": policy + "; frame-ancestors 'none'",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
  };
  return {
    envDir: hosted ? false : "..",
    define: { "import.meta.env.VITE_API_BASE": JSON.stringify(api) },
    cacheDir: mode === "e2e" ? "node_modules/.vite-e2e" : undefined,
    plugins: [
      react(),
      tailwind(),
      {
        name: "built-account-policy",
        apply: "build",
        transformIndexHtml() {
          return [
            {
              tag: "meta",
              attrs: {
                "http-equiv": "Content-Security-Policy",
                content: policy,
              },
              injectTo: "head-prepend",
            },
          ];
        },
      },
    ],
    preview: { headers },
    build: { license: { fileName: "licenses/dependencies.md" } },
    server: {
      headers,
      host: "127.0.0.1",
      port: mode === "e2e" ? 5181 : 5173,
      strictPort: true,
      proxy: {
        "/api":
          mode === "e2e" ? "http://127.0.0.1:8011" : "http://127.0.0.1:8000",
      },
    },
    test: {
      environment: "jsdom",
      include: ["tests/**/*.test.tsx"],
      maxWorkers: 1,
    },
  };
});
