import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/browser",
  workers: 1,
  webServer: [
    {
      cwd: "..",
      command:
        (process.platform === "win32"
          ? ".venv\\Scripts\\python.exe"
          : ".venv/bin/python") + " backend/tests/serve_browser.py",
      url: "http://127.0.0.1:8011/api/v1/ready",
      wait: {
        stdout:
          /Browser fixture: (?<sentinel_browser_fixture>sentinel-browser-[\w-]+)\r?\n/,
      },
    },
    {
      command: "npm run dev -- --mode e2e",
      url: "http://127.0.0.1:5181/api/v1/ready",
      env: { VITE_API_BASE: "/api/v1" },
    },
  ],
  use: {
    baseURL: "http://127.0.0.1:5181",
    channel: process.platform === "win32" ? "msedge" : "chromium",
    launchOptions: { executablePath: process.env.SENTINEL_TEST_BROWSER_PATH },
    reducedMotion: "reduce",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
  },
});
