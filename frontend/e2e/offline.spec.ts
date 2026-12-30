import { test as base, expect, type Page, type Route } from "@playwright/test";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { card, drag, Mac } from "./mac";

/** A build of the app, because the dev server's pages do nothing without it. `playwright.config.ts` says how it gets there. */
const APP = new URL("http://localhost:3105");

/**
 * The Mac at home, as a server of its own. What a service worker asks for can't be answered inside the test, and only a server can really be gone.
 * Its name ends in .localhost, which browsers trust like HTTPS, and isn't what the Mac itself uses.
 */
class Home {
  mac = new Mac(40);
  /** Takes requests and never answers, like some other Wi-Fi. */
  silent = false;
  /** Everything that was asked for since it was last looked at. */
  asked: string[] = [];
  private server = http.createServer((from, to) => void this.handle(from, to));
  private port = 0;
  get address() {
    return `http://phone.localhost:${this.port}`;
  }

  back = () =>
    new Promise<void>((ready) =>
      this.server.listen(this.port, "127.0.0.1", () => {
        this.port = (this.server.address() as AddressInfo).port;
        ready();
      }),
    );

  cut = () =>
    new Promise<void>((gone) => {
      this.server.close(() => gone());
      this.server.closeAllConnections();
    });

  private async handle(from: http.IncomingMessage, to: http.ServerResponse) {
    if (this.silent) return;
    this.asked.push(from.url!);
    if (!/^\/(api|files)\//.test(from.url!)) {
      const app = http.request({ host: APP.hostname, port: APP.port, path: from.url, method: from.method, headers: { ...from.headers, host: APP.host } }, (answer) => {
        to.writeHead(answer.statusCode!, answer.headers);
        answer.pipe(to);
      });
      app.on("error", () => to.destroy());
      return from.pipe(app);
    }
    const chunks: Buffer[] = [];
    for await (const chunk of from) chunks.push(chunk as Buffer);
    const body = Buffer.concat(chunks);
    const request = { url: () => this.address + from.url, method: () => from.method, headers: () => from.headers, postDataBuffer: () => body, postDataJSON: () => (body.length ? JSON.parse(body.toString()) : null) };
    const fulfill = async ({ status = 200, contentType = "application/json", body: text, json }: { status?: number; contentType?: string; body?: string; json?: unknown } = {}) => {
      to.writeHead(status, { "Content-Type": contentType });
      to.end(json === undefined ? text : JSON.stringify(json));
    };
    await this.mac.handle({ request: () => request, fulfill, abort: async () => void to.destroy() } as unknown as Route);
  }
}

const test = base.extend<{ home: Home }>({
  home: async ({ page }, provide) => {
    await page.addInitScript(() => {
      localStorage.setItem("trip-sorter:learned", "1");
      localStorage.setItem("trip-sorter:similar", "pairs");
    });
    const home = new Home();
    await home.back();
    await provide(home);
    if (home["server"].listening) await home.cut();
  },
});

const ready = (page: Page) => page.getByRole("heading", { name: "Ready without Wi-Fi" });

async function take(page: Page, home: Home) {
  await page.goto(`${home.address}/trips/1`);
  await page.getByRole("link", { name: /^Take it with you/ }).click();
  await page.getByRole("button", { name: /^Take it with you/ }).click();
  await expect(ready(page)).toBeVisible({ timeout: 30000 });
}

/** Chooses for the photo on screen and waits for the next. */
async function choose(page: Page, key: string) {
  const id = await card(page).getAttribute("data-id");
  await page.keyboard.press(key);
  await expect(card(page)).not.toHaveAttribute("data-id", id!);
}

test("a trip that was taken along is sorted without the Mac, and the choices get there", async ({ page, home }) => {
  await take(page, home);
  await home.cut();
  await page.goto(`${home.address}/trips/1/sort`);
  await expect(card(page)).toHaveAttribute("data-id", "1");
  await expect.poll(() => card(page).locator("img").last().evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
  await drag(page, 220, 10);
  await expect(card(page)).toHaveAttribute("data-id", "2");
  const keys = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"];
  for (let i = 1; i < 30; i++) await choose(page, keys[i % 4]);
  await expect(page.getByText("30 waiting for your Mac")).toBeVisible();

  await page.reload();
  await expect(card(page)).toHaveAttribute("data-id", "31");
  await expect(page.getByText("30 waiting for your Mac")).toBeVisible();
  // Also what was chosen before the page was closed.
  for (const id of [30, 29]) {
    await page.getByRole("button", { name: "Undo" }).click();
    await expect(card(page)).toHaveAttribute("data-id", String(id));
  }

  // On the Mac meanwhile: chosen by the same person, removed, and turned.
  home.mac.change(2, { votes: { 1: "share" } });
  home.mac.items = home.mac.items.filter((m) => m.id !== 3);
  home.mac.change(4, { v: 2, o: 6, w: 4000, h: 6000 });
  await home.back();
  await expect(page.getByText("waiting for your Mac")).toBeHidden({ timeout: 20000 });
  await expect.poll(() => home.mac.items.filter((m) => m.votes[1]).length).toBe(27);
  const wanted = Object.fromEntries(Array.from({ length: 28 }, (_, i) => [i + 1, i ? ["reject", "album", "share", "maybe"][i % 4] : "album"]).filter(([id]) => id !== 3));
  expect(Object.fromEntries(home.mac.items.filter((m) => m.votes[1]).map((m) => [m.id, m.votes[1]]))).toEqual({ ...wanted, 2: "share" });
  await expect(page.getByText("2 choices from this phone weren't taken.")).toBeVisible();

  await page.goto(`${home.address}/trips/1`);
  await expect(page.getByText("P2.jpg: Album on this phone, but you chose Share on another device.")).toBeVisible();
  await expect(page.getByText("P3.jpg: Share on this phone, but it isn't in the trip anymore.")).toBeVisible();
  await page.getByRole("button", { name: "OK" }).click();
  await page.reload();
  await expect(page.getByRole("link", { name: /^Take it with you/ })).toContainText("Ready without Wi-Fi");
  await expect(page.getByText("weren't taken")).toBeHidden();
});

test("another Wi-Fi that never answers is the same as none", async ({ page, home }) => {
  await take(page, home);
  home.silent = true;
  // The icon in the tab never comes, and nobody misses it.
  await page.goto(`${home.address}/trips/1/sort`, { waitUntil: "commit" });
  await expect(card(page)).toHaveAttribute("data-id", "1", { timeout: 15000 });
  await choose(page, "ArrowRight");
  await expect(page.getByText("1 waiting for your Mac")).toBeVisible();
});

test("what needs the Mac says so, and the rest still opens", async ({ page, home }) => {
  await take(page, home);
  await home.cut();
  await page.goto(`${home.address}/trips/1`);
  await page.getByRole("link", { name: "Finish", exact: true }).click();
  await expect(page.getByRole("heading", { name: "This page needs your Mac" })).toBeVisible();
  await page.getByRole("link", { name: /^Sort / }).click();
  await expect(card(page)).toHaveAttribute("data-id", "1");
  await page.keyboard.press("r");
  await expect(page.getByText("That needs your Mac.", { exact: false })).toBeVisible();
});

test("a phone that's full keeps the card and says so", async ({ page, home }) => {
  await take(page, home);
  await home.cut();
  await page.goto(`${home.address}/trips/1/sort`);
  await expect(card(page)).toHaveAttribute("data-id", "1");
  await page.evaluate(() => {
    for (let size = 1 << 20; size; size >>= 1)
      try {
        for (let i = 0; ; i++) localStorage.setItem(`fill:${size}:${i}`, "x".repeat(size));
      } catch {}
  });
  await page.keyboard.press("ArrowRight");
  await expect(page.getByText("This phone is full, so it can't keep another choice.", { exact: false })).toBeVisible();
  await expect(card(page)).toHaveAttribute("data-id", "1");
});

test("removing it leaves only choices that still wait", async ({ page, home }) => {
  await take(page, home);
  await home.cut();
  await page.goto(`${home.address}/trips/1/sort`);
  await choose(page, "ArrowRight");
  await page.goto(`${home.address}/trips/1/take`);
  await page.getByRole("button", { name: "Remove from this phone" }).click();
  await expect(page.getByText("1 choice that your Mac doesn't have yet stays here until it does.", { exact: false })).toBeVisible();
  const left = await page.evaluate(async () => ({ caches: await caches.keys(), workers: (await navigator.serviceWorker.getRegistrations()).length, kept: Object.keys(localStorage).filter((k) => k.startsWith("trip-sorter:taken") || k.startsWith("trip-sorter:vote:")) }));
  expect(left).toEqual({ caches: [], workers: 0, kept: ["trip-sorter:vote:1:1"] });
  await home.back();
  await page.goto(`${home.address}/trips/1`);
  await expect.poll(() => home.mac.items[0].votes[1]).toBe("album");
});

test("a phone that was signed out on the Mac keeps nothing but its choices", async ({ page, home }) => {
  await take(page, home);
  await home.cut();
  await page.goto(`${home.address}/trips/1/sort`);
  await choose(page, "ArrowRight");
  home.mac.signedIn = false;
  await home.back();
  await expect(page).toHaveURL(/\/pair/, { timeout: 20000 });
  await expect(page.getByText("1 choice is still on this device.", { exact: false })).toBeVisible();
  expect(await page.evaluate(() => caches.keys())).toEqual([]);
  await page.getByLabel(/code/i).fill(home.mac.code);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect.poll(() => home.mac.items[0].votes[1], { timeout: 20000 }).toBe("album");
});

test("someone who isn't the owner has nobody else's votes on their phone", async ({ page, home }) => {
  home.mac.me = { id: 2, name: "Alex", role: "voter" };
  home.mac.change(1, { votes: { 1: "reject", 2: "album" } });
  await take(page, home);
  const stored = await page.evaluate(async () => (await (await caches.match("/api/trips/1/media"))!.json()).media.map((m: { votes: object }) => m.votes));
  expect(stored[0]).toEqual({ 2: "album" });
});

test("someone who takes nothing along gets nothing of it", async ({ page, home }) => {
  await page.goto(`${home.address}/trips/1/sort`);
  await choose(page, "ArrowRight");
  await expect.poll(() => home.mac.sent("media/1/vote").length).toBe(1);
  expect(home.mac.sent("media/1/vote")[0]).not.toHaveProperty("saw");
  const left = await page.evaluate(async () => [await caches.keys(), (await navigator.serviceWorker.getRegistrations()).length, localStorage.getItem("trip-sorter:taken")]);
  expect(left).toEqual([[], 0, null]);
  expect(home.asked.filter((path) => /sw\.js|\/size|\/https/.test(path))).toEqual([]);
});

test("the Mac shows what each phone needs once", async ({ page, home }) => {
  await page.route(/\/(api|files)\//, home.mac.handle);
  await page.goto(`${APP.origin}/trips/1/take`);
  await page.getByRole("button", { name: "Make the certificate" }).click();
  await expect(page.getByRole("heading", { name: "On each phone, once" })).toBeVisible();
  await expect(page.getByText("my-mac.local:3443", { exact: false }).first()).toBeVisible();
  await page.getByRole("button", { name: "Turn it off on this Mac" }).click();
  await expect(page.getByRole("button", { name: "Make the certificate" })).toBeVisible();
});
