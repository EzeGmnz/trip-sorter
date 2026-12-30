import { defineConfig, devices } from "@playwright/test";

const PORT = 3105;
/** Going without the Mac only works in a build, so its tests are a run of their own: `npm run test:e2e` does both. */
const offline = !!process.env.OFFLINE;

export default defineConfig({
  testDir: "e2e",
  [offline ? "testMatch" : "testIgnore"]: "offline.spec.ts",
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
    // The dev server has its own output folder, and so does this build, so tests never replace one that's in use.
    command: offline ? `npx next build && npx next start -H 127.0.0.1 -p ${PORT}` : `npx next dev --port ${PORT}`,
    url: `http://localhost:${PORT}/pair`,
    // Every request is answered inside the tests. This makes sure none can reach a real backend.
    env: { BACKEND_URL: "http://127.0.0.1:9", NEXT_TELEMETRY_DISABLED: "1", ...(offline && { SORTER_BUILD: ".next/e2e" }) },
    timeout: 120000,
  },
});
