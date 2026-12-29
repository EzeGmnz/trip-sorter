// Takes a picture of every screen and state of the app, on a phone and on a Mac.
// Start the app first: cd frontend && BACKEND_URL=http://127.0.0.1:9 npx next dev --port 3205
import { mkdirSync, writeFileSync } from "node:fs";
import { chromium, type Page } from "@playwright/test";
import type { Job } from "../frontend/lib/api";
import { idOf, LIST, Trip, type Progress } from "./trip";

const out = process.argv[2] ?? "/tmp/ts-design/shots";
const only = process.argv[3] && new RegExp(process.argv[3]);
mkdirSync(out, { recursive: true });
const SIZES = {
  phone: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true },
  mac: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 },
  side: { viewport: { width: 844, height: 390 }, deviceScaleFactor: 1, isMobile: true, hasTouch: true },
  tablet: { viewport: { width: 820, height: 1180 }, deviceScaleFactor: 1, isMobile: true, hasTouch: true },
};
type State = { name: string; path: string; progress?: Progress; first?: boolean; loupe?: boolean; on?: ("phone" | "mac")[]; full?: boolean; prepare?: (t: Trip) => void; then?: (p: Page, t: Trip) => Promise<unknown>; wait?: number };

const running = (kind: Job["kind"], done: number, total: number): Job => ({ id: 90, kind, state: "running", done, total, message: "", error: "", result: {} });
const finished = (t: Trip) => {
  Object.assign(t.trip, { finished: true });
  t.division = { ...t.division, made: t.division.by };
  for (const m of t.items) m.made = [m.votes[1] === "maybe" || (m.votes[1] === "reject" && m.source === 2) ? "" : m.votes[1], m.o, m.frame, ""];
  t.jobs = [{ ...running("finish", 9, 9), state: "done", result: { album: 172, share: 38, rejected: 131, check_crop: 3, problems: [], folder: "/Users/sam/Trip Sorter/Photos/02 Trips/Azores, September" } }];
};
const button = (name: string | RegExp) => (p: Page) => p.getByRole("button", { name }).first().click();
const T = "/trips/1";
const STATES: State[] = [
  { name: "trips", path: "/", prepare: (t) => void (t.trips = LIST) },
  { name: "trips-empty", path: "/", prepare: (t) => void (t.trips = []) },
  { name: "trips-add", path: "/", prepare: (t) => void (t.trips = LIST), then: button("Add a trip") },
  { name: "trips-loading", path: "/", prepare: (t) => void (t.stuck = /trips$/), wait: 900 },
  { name: "trips-error", path: "/", prepare: (t) => void (t.failing = /trips$/) },
  { name: "offline", path: "/", prepare: (t) => void (t.offline = true) },
  { name: "unpaired", path: "/", prepare: (t) => void (t.signedIn = false), wait: 1200 },
  { name: "pair", path: "/pair" },
  { name: "pair-wrong", path: "/pair", then: async (p) => { await p.getByRole("textbox").fill("WRNG1234"); await p.waitForTimeout(600); } },
  { name: "people", path: "/people" },
  { name: "people-invite", path: "/people", then: button(/Connect a device/) },
  { name: "add", path: `${T}/add`, progress: "none", prepare: (t) => { t.items = []; t.sources = []; } },
  { name: "add-found", path: `${T}/add`, progress: "none", prepare: (t) => { t.items = []; t.sources = []; }, then: button(/On a camera or card/) },
  { name: "add-phone", path: `${T}/add`, then: button(/On a(nother)? phone/) },
  { name: "add-folder", path: `${T}/add`, then: button(/In a folder on this Mac/) },
  { name: "add-dropbox", path: `${T}/add`, prepare: (t) => { t.dropbox = { ...t.dropbox, connected: true, name: "sam@example.com" }; }, then: button(/In Dropbox/) },
  { name: "send", path: "/send?trip=1#x" },
  { name: "add-running", path: `${T}/add`, prepare: (t) => { t.jobs = [running("import", 121, 318)]; } },
  { name: "add-done", path: `${T}/add`, prepare: (t) => { t.jobs = [{ ...running("import", 1, 1), state: "done", result: { added: 104, duplicates: 12, problems: [{ file: "DSC_2210.NEF", problem: "This file couldn't be read from the card." }] } }]; } },
  { name: "trip-empty", path: T, prepare: (t) => { t.items = []; t.sources = []; } },
  { name: "trip-importing", path: T, prepare: (t) => { t.items = []; t.jobs = [running("import", 121, 318)]; } },
  { name: "trip-new", path: T, progress: "none", full: true },
  { name: "trip", path: T, prepare: (t) => { t.withParts().withPeople(); }, full: true },
  { name: "trip-sorted", path: T, progress: "all", prepare: (t) => { t.withParts().withPeople(); }, full: true },
  { name: "trip-finished", path: T, progress: "all", prepare: (t) => { t.withParts(); finished(t); } },
  { name: "trip-loading", path: T, prepare: (t) => void (t.stuck = /media$/), wait: 900 },
  { name: "trip-error", path: T, prepare: (t) => void (t.failing = /trips\/1/) },
  { name: "fog", path: T, prepare: (t) => { t.withParts(); for (const m of t.items) m.color = [0.7, 0.004, (m.id * 47) % 360]; } },
  { name: "fog-sort", path: `${T}/sort`, prepare: (t) => { t.withParts(); for (const m of t.items) m.color = [0.7, 0.012, 230]; } },
  { name: "unknown", path: T, prepare: (t) => { t.withParts(); for (const m of t.items) m.color = null; } },
  { name: "sort-first", path: `${T}/sort`, progress: "none", first: true },
  { name: "sort-wide", path: `${T}/sort?at=${idOf("d4-b03")}`, prepare: (t) => { t.withParts(); } },
  { name: "sort-tall", path: `${T}/sort`, prepare: (t) => { t.withParts(); for (const m of t.items) if (m.id < idOf("d4-b07")) m.votes[1] ??= "album"; } },
  { name: "sort-similar", path: `${T}/sort`, prepare: (t) => { t.withParts(); for (const m of t.items) if (m.id < idOf("d2-c03")) m.votes[1] ??= "album"; else if (m.id === idOf("d2-c03")) { m.votes = { 2: "album" }; m.soft = true; } } },
  { name: "sort", path: `${T}/sort`, prepare: (t) => { t.withParts(); } },
  { name: "sort-swipe", path: `${T}/sort`, prepare: (t) => { t.withParts(); }, then: async (p) => { const b = (await p.getByTestId("card").first().boundingBox())!; const [x, y] = [b.x + b.width / 2, b.y + b.height / 2]; await p.mouse.move(x, y); await p.mouse.down(); await p.mouse.move(x + 90, y - 6, { steps: 8 }); } },
  { name: "sort-filters", path: `${T}/sort`, prepare: (t) => { t.withParts().withPeople(); }, then: button("Filters") },
  { name: "sort-end", path: `${T}/sort`, progress: "all", prepare: (t) => { t.groups[43] = false; } },
  { name: "sort-end-filter", path: `${T}/sort?part=1&choice=todo`, progress: "all", prepare: (t) => { t.withParts(); } },
  { name: "sort-loading", path: `${T}/sort`, prepare: (t) => void (t.stuck = /media$/), wait: 900 },
  { name: "sort-error", path: `${T}/sort`, prepare: (t) => void (t.failing = /media$/) },
  { name: "grid", path: `${T}/grid`, prepare: (t) => { t.withParts(); } },
  { name: "grid-select", path: `${T}/grid`, prepare: (t) => { t.withParts(); }, then: async (p) => { await button("Select")(p); for (const i of [1, 4, 5]) await p.locator("li[data-id] button").nth(i).click(); } },
  { name: "grid-open", path: `${T}/grid?photo=${idOf("d4-b03")}`, prepare: (t) => { t.withParts(); } },
  { name: "grid-filters", path: `${T}/grid`, prepare: (t) => { t.withParts().withPeople(); }, then: button("Filters") },
  { name: "grid-filtered", path: `${T}/grid?part=4&choice=share`, progress: "all", prepare: (t) => { t.withParts(); } },
  { name: "grid-nothing", path: `${T}/grid?part=4&choice=maybe&day=2026-09-05`, prepare: (t) => { t.withParts(); } },
  { name: "similar", path: `${T}/duplicates` },
  { name: "similar-loupe", path: `${T}/duplicates`, loupe: true },
  { name: "similar-result", path: `${T}/duplicates`, on: ["phone"], then: async (p) => { for (let i = 0; i < 6; i++) { const b = p.getByRole("button", { name: /^Keep (DSC|IMG)/ }).first(); if (!(await p.getByTestId("pair").count())) break; await b.click(); await p.waitForTimeout(350); } } },
  { name: "similar-done", path: `${T}/duplicates`, progress: "all" },
  { name: "similar-none", path: `${T}/duplicates`, prepare: (t) => { for (const m of t.items) m.group = null; t.groups = {}; } },
  { name: "compare", path: `${T}/compare` },
  { name: "split", path: `${T}/sort`, prepare: (t) => { t.withParts(); t.split(); t.decide(187 + 1, 2, "reject"); } },
  { name: "video", path: `${T}/sort`, prepare: (t) => { t.withParts(); for (const m of t.items) if (m.id === 188) Object.assign(m, { kind: "video", seconds: 12 }); } },
  { name: "live", path: `${T}/sort`, prepare: (t) => { for (const m of t.items) m.live = true; }, then: button("Choose frame") },
  { name: "part-picker", path: `${T}/grid`, prepare: (t) => { t.withParts(); }, then: async (p) => { await button("Select")(p); await p.locator("li[data-id] button").nth(1).click(); await button("Part")(p); } },
  { name: "photo-map", path: `${T}/grid?photo=${idOf("d4-b03")}`, prepare: (t) => { t.withParts(); t.maps[`photo=${idOf("d4-b03")}`] = { minutes: null, pins: [{ x: 200, y: 150, parts: [], count: 1, lent: 0 }] }; }, then: button("Where it was") },
  { name: "compare-none", path: `${T}/compare`, prepare: (t) => { for (const m of t.items) if (m.votes[1] === "maybe") m.votes[1] = "album"; } },
  { name: "who-off", path: `${T}/who` },
  { name: "who-running", path: `${T}/who`, prepare: (t) => { t.finding = { state: "running", done: 120, total: 318, error: "" }; } },
  { name: "who", path: `${T}/who`, prepare: (t) => { t.withPeople(); } },
  { name: "who-suggested", path: `${T}/who`, prepare: (t) => { t.withPeople(false); } },
  { name: "who-person", path: `${T}/who`, prepare: (t) => { t.withPeople(); }, then: (p) => p.getByRole("button", { name: /Alba/ }).click() },
  { name: "parts-off", path: `${T}/parts` },
  { name: "parts", path: `${T}/parts`, full: true, prepare: (t) => { t.withParts(); t.parts[3].name = ""; t.parts[4].name = ""; } },
  { name: "parts-map", path: `${T}/parts`, prepare: (t) => { t.withParts(); t.maps[""] = { pins: [{ x: 90, y: 80, parts: [1], count: 54, lent: 0 }, { x: 180, y: 150, parts: [2, 5], count: 138, lent: 0 }, { x: 300, y: 210, parts: [4], count: 60, lent: 60 }] }; } },
  { name: "parts-edit", path: `${T}/parts`, prepare: (t) => { t.withParts(); }, then: button(/Crater lake/) },
  { name: "finish-early", path: `${T}/finish`, full: true, prepare: (t) => { t.withParts(); } },
  { name: "finish", path: `${T}/finish`, prepare: (t) => { t.withParts(); for (const m of t.items) m.votes[1] ??= m.votes[2] ?? "album"; } },
  { name: "finish-ready", path: `${T}/finish`, progress: "all", full: true, prepare: (t) => { t.withParts(); for (const m of t.items) if (m.votes[1] === "maybe") m.votes[1] = "reject"; } },
  { name: "finish-running", path: `${T}/finish`, progress: "all", prepare: (t) => { t.jobs = [running("finish", 64, 341)]; } },
  { name: "finish-google-setup", path: `${T}/finish`, progress: "all", full: true, prepare: (t) => { t.withParts(); finished(t); } },
  { name: "finish-google-signin", path: `${T}/finish`, progress: "all", full: true, prepare: (t) => { finished(t); t.google.configured = true; } },
  { name: "finish-google-upload", path: `${T}/finish`, progress: "all", full: true, prepare: (t) => { t.withParts(); finished(t); t.google = { configured: true, connected: true, account: "sam@example.com" }; } },
  { name: "finish-google-running", path: `${T}/finish`, progress: "all", prepare: (t) => { finished(t); t.jobs.unshift({ ...running("upload", 58, 172), id: 91 }); t.google = { configured: true, connected: true, account: "sam@example.com" }; } },
  { name: "finish-done", path: `${T}/finish`, progress: "all", full: true, prepare: (t) => { t.withParts(); finished(t); t.google = { configured: true, connected: true, account: "sam@example.com" }; Object.assign(t.trip, { album_verified: true, album_url: "https://photos.google.com/x" }); Object.assign(t.space, { album_verified: true, album_files: 172 }); t.jobs.unshift({ ...running("upload", 1, 1), id: 91, state: "done", result: { count: 172, uploaded: 172, already: 0, removed: 0, problems: [] } }); } },
  { name: "look-none", path: `${T}/look`, prepare: (t) => { t.nearby = [{ path: "/a", file: "Meadow.cube", folder: "Videos/Looks" }]; } },
  { name: "look", path: `${T}/look`, full: true, prepare: (t) => { t.addLook({ name: "Meadow" }); t.addLook({ name: "Late sun", takes: "srgb" }); t.addLook({ name: "Haze", takes: "applelog" }); t.look = { id: 1, strength: 70 }; } },
  { name: "look-photo", path: `${T}/grid?photo=${idOf("d4-b03")}`, prepare: (t) => { t.addLook({ name: "Meadow" }); t.addLook({ name: "Late sun" }); t.look = { id: 1, strength: 70 }; }, then: (p) => p.getByRole("button", { name: "Look", exact: true }).click() },
  { name: "assistants", path: "/assistants", prepare: (t) => { t.assistants.on = true; } },
  { name: "assistants-off", path: "/assistants" },
  { name: "finish-voter", path: `${T}/finish`, prepare: (t) => { t.me = { id: 2, name: "Alex", role: "voter" }; } },
];

/** What a finger or an eye would struggle with: small targets, and how far down the page the main action is. */
const measure = (page: Page) =>
  page.evaluate(() => {
    const seen = (e: Element) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true });
    const targets = [...document.querySelectorAll<HTMLElement>("button, a[href], input, select, summary, [role=slider]")].filter(seen).map((e) => {
      const { x, y, width: w, height: h } = (e.closest("label") ?? e).getBoundingClientRect();
      return { what: (e.getAttribute("aria-label") ?? e.textContent ?? "").trim().slice(0, 40), x: Math.round(x), y: Math.round(y), w: Math.round(w), h: Math.round(h) };
    });
    const primary = [...document.querySelectorAll<HTMLElement>(".button.primary")].filter(seen).map((e) => ({ what: e.textContent, y: Math.round(e.getBoundingClientRect().y + scrollY) }));
    const sizes: Record<string, number> = {};
    for (const e of document.querySelectorAll<HTMLElement>("body *")) if (seen(e) && [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent!.trim())) { const s = getComputedStyle(e); const k = `${s.fontSize}/${s.fontWeight}`; sizes[k] = (sizes[k] ?? 0) + 1; }
    return { height: document.documentElement.scrollHeight, small: targets.filter((t) => t.w > 0 && (t.w < 44 || t.h < 44)), count: targets.length, primary, sizes };
  });

const browser = await chromium.launch({ channel: "chrome", args: ["--use-angle=metal"] });
const found: Record<string, unknown> = {};
for (const [device, options] of Object.entries(SIZES)) {
  for (const s of STATES) {
    if ((!only && !["phone", "mac"].includes(device)) || (only && !only.test(`${s.name}.${device}`)) || (s.on && !s.on.includes(device as "phone"))) continue;
    const context = await browser.newContext({ ...options, baseURL: "http://localhost:3205", reducedMotion: "reduce" });
    const page = await context.newPage();
    const trip = new Trip(s.progress);
    s.prepare?.(trip);
    if (!s.first) await page.addInitScript(() => localStorage.setItem("trip-sorter:learned", "1"));
    if (!s.loupe) await page.addInitScript(() => localStorage.setItem("trip-sorter:similar", "pairs"));
    await trip.connect(page);
    try {
      await page.goto(s.path, { waitUntil: s.wait ? "domcontentloaded" : "load" });
      await page.waitForFunction(() => !document.querySelector(".loading") , undefined, { timeout: s.wait ? s.wait : 15000 }).catch(() => {});
      if (s.then) await s.then(page, trip);
      await page.waitForTimeout(s.wait ?? 450);
      await page.screenshot({ path: `${out}/${s.name}.${device}.png` });
      if (s.full) {
        // The rest of the page, a screen at a time.
        const more = await page.evaluate(() => Math.ceil(document.documentElement.scrollHeight / innerHeight) - 1);
        for (let i = 1; i <= Math.min(more, 4); i++) {
          await page.evaluate((n) => scrollTo(0, n * (innerHeight - 130)), i);
          await page.waitForTimeout(250);
          await page.screenshot({ path: `${out}/${s.name}.${device}.${i + 1}.png` });
        }
        await page.evaluate(() => scrollTo(0, 0));
      }
      found[`${s.name}.${device}`] = await measure(page);
    } catch (e) {
      console.log(`${s.name}.${device}: ${String(e).split("\n")[0]}`);
      await page.screenshot({ path: `${out}/${s.name}.${device}.png` }).catch(() => {});
    }
    await context.close();
  }
}
await browser.close();
writeFileSync(`${out}/measured${only ? "-some" : ""}.json`, JSON.stringify(found, null, 1));
console.log(`${Object.keys(found).length} pictures`);
