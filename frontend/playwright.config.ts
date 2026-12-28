import { defineConfig, devices } from "@playwright/test";

const PORT = 3105;

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  workers: 4,
  timeout: 45000,
  expect: { timeout: 10000 },
  reporter: "list",
  use: { baseURL: `http://localhost:${PORT}`, trace: "retain-on-failure" },
  projects: [
    { name: "Desktop Chrome", use: { ...devices["Desktop Chrome"], channel: "chrome" } },
    { name: "iPhone WebKit", use: { ...devices["iPhone 15"] } },
  ],
  webServer: {
    // The dev server has its own output folder, so tests never replace a build that's in use.
    command: `npx next dev --port ${PORT}`,
    url: `http://localhost:${PORT}/pair`,
    // Every request is answered inside the tests. This makes sure none can reach a real backend.
    env: { BACKEND_URL: "http://127.0.0.1:9", NEXT_TELEMETRY_DISABLED: "1" },
    timeout: 120000,
  },
});
