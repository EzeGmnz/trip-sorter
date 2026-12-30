import type { Locator, Page } from "@playwright/test";
import { expect, test, type Mac } from "./mac";

/** Measures where everything stands, on the main pages at the sizes that go wrong first. `troubles` says which two things collide. */

type Size = { width: number; height: number; safe?: [top: number, right: number, bottom: number, left: number] };
const PHONES: Size[] = [
  { width: 320, height: 568 },
  { width: 393, height: 660 },
  { width: 393, height: 852, safe: [59, 0, 34, 0] },
  { width: 568, height: 320 },
  { width: 852, height: 393, safe: [0, 59, 21, 59] },
];
const MACS: Size[] = [
  { width: 768, height: 1024 },
  { width: 1280, height: 720 },
  { width: 1920, height: 1080 },
];

/** Runs in the page. The end of a page is measured too, because only there everything that floats has to be clear of the rest. */
function troubles([top, right, bottom, left]: number[]): string[] {
  type Box = { l: number; t: number; r: number; b: number };
  type Thing = { e: Element; box: Box; floats: Element | null; name: string; pressed: boolean };
  const CONTROL = "a[href], button, input, select, summary, label:has(input)";
  const [w, h] = [innerWidth, innerHeight];
  const page = document.documentElement;
  const root = [...document.querySelectorAll("dialog[open]")].at(-1) ?? document.body;
  const found: string[] = [];
  const boxOf = (e: { getBoundingClientRect(): DOMRect }): Box => (({ left: l, top: t, right: r, bottom: b }) => ({ l, t, r, b }))(e.getBoundingClientRect());
  const both = (a: Box, b: Box): Box => ({ l: Math.max(a.l, b.l), t: Math.max(a.t, b.t), r: Math.min(a.r, b.r), b: Math.min(a.b, b.b) });
  const real = ({ l, t, r, b }: Box) => r - l > 1.5 && b - t > 1.5;
  const parents = (e: Element) => {
    const all: Element[] = [];
    for (let p = e.parentElement; p; p = p.parentElement) all.push(p);
    return all;
  };
  const style = getComputedStyle;
  const shown = (e: Element) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && !e.closest(".visually-hidden, [inert], [aria-hidden=true]") && style(e).clipPath === "none";
  const nameOf = (e: Element) => `"${(e.getAttribute("aria-label") || e.textContent || e.tagName).replace(/\s+/g, " ").trim().slice(0, 40)}"`;
  const moves = (e: Element) => parents(e).find((p) => (/auto|scroll/.test(style(p).overflowY) && p.scrollHeight > p.clientHeight + 1) || (/auto|scroll/.test(style(p).overflowX) && p.scrollWidth > p.clientWidth + 1));
  const floating = (e: Element) => [e, ...parents(e)].find((p) => /fixed|sticky/.test(style(p).position)) ?? null;
  const cut = (e: Element, box: Box) => {
    let seen = box;
    for (const p of parents(e)) {
      if (style(p).overflowX !== "visible" && p !== document.body && p !== page) seen = both(seen, boxOf(p));
      if (style(p).position === "fixed" || p === root) break;
    }
    return seen;
  };

  const things: Thing[] = [];
  for (const e of root.querySelectorAll(CONTROL)) {
    if (!shown(e) || e.parentElement?.closest(CONTROL)) continue;
    const box = boxOf(e);
    const holder = floating(e);
    const still = !moves(e) && (holder ? style(holder).position === "fixed" : page.scrollHeight <= h + 1);
    // Photos may reach the edge everywhere. What scrolls up and down can still be too far to one side.
    const aside = !moves(e) && !e.querySelector("img, canvas, video") && (box.l < left - 1 || box.r > w - right + 1);
    if (aside || (still && (box.t < top - 1 || box.b > h - bottom + 1))) found.push(`${nameOf(e)} is outside the screen, or under its notch or home bar`);
    if (box.r - box.l < 43.5 || box.b - box.t < 43.5) if (!e.closest("p") && !e.matches("input[type=range]")) found.push(`${nameOf(e)} is only ${Math.round(box.r - box.l)} by ${Math.round(box.b - box.t)} px`);
    const seen = cut(e, box);
    if (!moves(e) && real(seen) && !e.querySelector("img, canvas, video") && seen.r - seen.l < box.r - box.l - 2) found.push(`${nameOf(e)} is cut off at the side`);
    if (real(seen)) things.push({ e, box: seen, floats: floating(e), name: nameOf(e), pressed: true });
  }
  const words = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (words.nextNode()) {
    const e = words.currentNode.parentElement!;
    if (!words.currentNode.textContent!.trim() || !shown(e) || e.closest("script, style, svg, option, nextjs-portal")) continue;
    const range = document.createRange();
    range.selectNodeContents(words.currentNode);
    const box = boxOf(range);
    if (!real(box)) continue;
    // Large words are set closer than their boxes, which have room for accents and tails.
    const air = Math.max(0, (box.b - box.t - parseFloat(style(e).lineHeight)) / 2) + 2;
    const tight = { ...box, t: box.t + air, b: box.b - air };
    const button = e.closest(".button, .chip, .panel > button");
    if (button) {
      const { l, r } = boxOf(button);
      if (tight.l < l - 0.5 || tight.r > r + 0.5) found.push(`the words of ${nameOf(button)} don't fit in it`);
    }
    const around = cut(e, tight);
    if (!moves(e) && real(around) && style(e).overflowX === "visible" && around.r - around.l < tight.r - tight.l - 2) found.push(`the words ${nameOf(e)} are cut off at the side`);
    const seen = both(around, style(e).overflowX === "visible" ? tight : boxOf(e));
    if (!e.closest(CONTROL) && real(seen)) things.push({ e, box: seen, floats: floating(e), name: nameOf(e), pressed: false });
  }
  if (page.scrollWidth > page.clientWidth + 1) found.push(`the page is ${page.scrollWidth - page.clientWidth} px wider than the screen`);

  // Only what stands still next to each other can collide. The rest scrolls past, and is measured again at the end of the page.
  const atEnd = scrollY >= page.scrollHeight - h - 1;
  const inView = things.filter(({ box }) => box.b > 0 && box.t < h && box.r > 0 && box.l < w);
  inView.forEach((a, i) => {
    for (const b of inView.slice(i + 1)) {
      if (a.e.contains(b.e) || b.e.contains(a.e) || !(a.pressed || b.pressed)) continue;
      // What's over a photo on purpose has `.over` or `.chip`. Not what floats: at the end of the page, a photo under that can't be seen at all.
      const picture = [a, b].find(({ e }) => e.querySelector("img, canvas, video"));
      if (a.e.querySelector("img") && b.e.querySelector("img")) continue;
      if (picture && picture.floats === (picture === a ? b : a).floats && (picture === a ? b : a).e.closest(".over, .chip")) continue;
      const over = both(a.box, b.box);
      const [x, y] = [over.r - over.l, over.b - over.t];
      const passes = a.floats !== b.floats && page.scrollHeight > h + 1 && !(atEnd && Math.min(a.box.t, b.box.t) > h / 2);
      if (x > 1 && y > 1) {
        if (!passes) found.push(`${a.name} and ${b.name} overlap by ${Math.round(x)} by ${Math.round(y)} px`);
      } else if (a.pressed && b.pressed && a.floats === b.floats && ((x > 4 && y > -3.9) || (y > 4 && x > -3.9))) {
        const around = parents(a.e).find((p) => p.contains(b.e))!;
        const together = around.closest(".panel, .over, .actions, .list, [role=group], [role=radiogroup], nav, ul") || a.e.closest(".panel, [role=group]")?.contains(b.e) || (a.e.matches("label") && b.e.matches("label"));
        if (!together) found.push(`${a.name} and ${b.name} are only ${Math.max(0, Math.round(Math.max(-x, -y)))} px apart`);
      }
    }
  });
  return [...new Set(found)];
}

async function expectRoom(page: Page, phone: boolean) {
  const all: string[] = [];
  let before = "";
  for (const { width, height, safe = [0, 0, 0, 0] } of phone ? PHONES : MACS) {
    const notch = safe.join();
    await page.evaluate(([top, right, bottom, left]) => {
      const sheet = document.getElementById("notch") ?? document.head.appendChild(Object.assign(document.createElement("style"), { id: "notch" }));
      sheet.textContent = `:root { --safe-top: ${top}px !important; --safe-right: ${right}px !important; --safe-bottom: ${bottom}px !important; --safe-left: ${left}px !important; }`;
    }, safe);
    // A phone gets another notch by turning, so the page measures itself again.
    if (notch !== before) await page.setViewportSize({ width: height, height: width });
    before = notch;
    await page.setViewportSize({ width, height });
    const measure = async () => {
      await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
      return page.evaluate(troubles, safe);
    };
    await page.evaluate(() => scrollTo(0, 0));
    // Something may still be on its way to its place.
    let said: string[] = [];
    await expect.poll(async () => (said = await measure()).length, { timeout: 700, intervals: [50, 150, 300] }).toBe(0).catch(() => {});
    if (!said.length && (await page.evaluate(() => (scrollTo(0, document.documentElement.scrollHeight), scrollY > 0)))) said = await measure();
    all.push(...said.map((one) => `${width} x ${height}: ${one}`));
  }
  expect(all, "Things that stand in each other's way").toEqual([]);
}

const LONG = "Grandparents' golden wedding in Castellammare del Golfo";
/** A trip with everything at once: long names, tall and wide photos, a set, notes, parts and choices of someone else. */
function full(mac: Mac) {
  mac.trip.name = LONG;
  while (mac.items.length < 14) mac.items.push(mac.item(mac.items.length + 1));
  mac.items.forEach((m, i) => Object.assign(m, { w: i % 3 ? 6000 : 3000, h: 4000, group: i < 5 ? 5 : null }));
  mac.groups = { 5: false };
  mac.parts = [
    { id: 1, name: "Parque Nacional de Ordesa y Monte Perdido" },
    { id: 2, name: "Sintra" },
  ];
  mac.items.forEach((m, i) => (m.part = 1 + (i % 2)));
  Object.assign(mac.items[0], { live: true, soft: true, unsure: true, guessed: true, votes: { 1: "maybe", 2: "maybe" } });
  mac.items[1].votes = { 1: "maybe" };
}
/** A story and a post of three, so their editors have everything they can. */
function shared(mac: Mac) {
  full(mac);
  mac.items.forEach((m) => (m.votes = { 1: "share" }));
  const rest = mac.items.slice(4).map((m) => m.id);
  mac.stories = [{ photos: [1], layout: "", lines: null, gap: true }, { photos: [2, 3, 4], layout: "rows-1-2", lines: { bands: [0.6, 0.4], cells: [[1], [0.5, 0.5]] }, gap: true }, ...rest.map((id) => ({ photos: [id], layout: "", lines: null, gap: true }))];
  mac.posts = [[1], [2, 3, 4], ...rest.map((id) => [id])];
}
const done = (mac: Mac) => {
  full(mac);
  mac.items.forEach((m, i) => (m.votes = { 1: i % 2 ? "album" : "reject" }));
};
const press = (page: Page, name: string | RegExp) => page.getByRole("button", { name }).first().click();

type Case = { name: string; path: string; set?: (mac: Mac) => void; ready: (page: Page) => Promise<unknown> };
const see = (words: string | RegExp) => (page: Page) => page.getByText(words).first().waitFor();
const card = (page: Page) => page.getByTestId("card").first().waitFor();
const clocks = (mac: Mac) => {
  full(mac);
  const ids = mac.items.map((m) => m.id);
  mac.cameras = [
    { name: "Camera with a rather long name 7000", number: "4321", ids: ids.filter((id) => id % 2), hint: { seconds: 10800 } },
    { ids: ids.filter((id) => id % 2 === 0) },
  ];
};
/** Both photos, so everything that depends on them shows. */
const chooses = async (page: Page) => {
  await press(page, "Another camera. Choose a photo");
  await page.getByRole("dialog").locator("li button").nth(2).click();
  await page.getByText("than the camera says").waitFor();
};
const CASES: Case[] = [
  { name: "the trips", path: "/", set: full, ready: see(LONG) },
  {
    name: "a trip with something to hear",
    path: "/trips/1",
    set: (mac) => {
      full(mac);
      mac.notices = [{ id: 1, file: "P1.jpg", problem: "It was edited while the app was closed, so it stays where it is" }];
    },
    ready: see("Around this trip"),
  },
  { name: "sorting", path: "/trips/1/sort?choice=maybe", set: full, ready: card },
  { name: "the filters", path: "/trips/1/sort", set: full, ready: async (page) => (await card(page), await press(page, "Filters")) },
  { name: "the end of sorting", path: "/trips/1/sort", set: done, ready: see("All sorted") },
  { name: "similar shots", path: "/trips/1/duplicates", set: full, ready: see("1 of 1") },
  { name: "grid", path: "/trips/1/grid?part=1", set: full, ready: see("7 items") },
  { name: "selecting", path: "/trips/1/grid", set: full, ready: async (page) => (await press(page, "Select"), await press(page, /^Select all/)) },
  { name: "grid with the filters", path: "/trips/1/grid", set: full, ready: async (page) => (await press(page, "Filters"), await page.getByRole("button", { name: "Close filters" }).waitFor()) },
  { name: "one photo", path: "/trips/1/grid?photo=2", set: full, ready: async (page) => page.getByRole("button", { name: "Close" }).waitFor() },
  { name: "search", path: "/trips/1/grid", set: full, ready: async (page) => (await press(page, "Search"), await page.getByRole("searchbox").fill("blue door in Sintra")) },
  {
    name: "search, turned off",
    path: "/trips/1/grid",
    set: (mac) => {
      full(mac);
      mac.search.on = false;
    },
    ready: async (page) => (await press(page, "Search"), await page.getByRole("searchbox").fill("blue door"), await page.getByText("Turn on").first().waitFor()),
  },
  { name: "comparing", path: "/trips/1/compare", set: full, ready: see("1 of 1") },
  { name: "finishing", path: "/trips/1/finish", set: done, ready: see("Make the folders") },
  { name: "stories and feed", path: "/trips/1/share", set: shared, ready: (page) => page.getByTestId("tile").first().waitFor() },
  { name: "a story of three", path: "/trips/1/share", set: shared, ready: async (page) => (await page.getByTestId("tile").nth(1).click(), await page.getByTestId("cropper").first().waitFor()) },
  { name: "a camera's clock", path: "/trips/1/clock", set: clocks, ready: see("Which camera?") },
  { name: "a camera's clock from two photos", path: "/trips/1/clock?photo=1", set: clocks, ready: chooses },
  { name: "adding", path: "/trips/1/add", set: full, ready: see("Where are the photos?") },
];

for (const { name, path, set, ready } of CASES)
  test(`${name}: nothing stands in the way of anything else`, async ({ page, mac, isMobile }) => {
    set?.(mac);
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto(path);
    await ready(page);
    await expectRoom(page, isMobile);
  });

test("menus are as high as everything else that's pressed", async ({ page, mac }) => {
  full(mac);
  mac.parts = [
    { id: 1, name: "Sintra" },
    { id: 2, name: "Lisbon" },
  ];
  await page.goto("/trips/1/parts");
  await page.getByRole("button", { name: /^Sintra/ }).click();
  const menu = page.getByRole("dialog").getByRole("combobox");
  expect((await menu.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  // An iPhone zooms in on smaller text.
  await expect(menu).toHaveCSS("font-size", "16px");
});

test("what a filter shows stands in the middle of its bar", async ({ page, mac, isMobile }) => {
  test.skip(isMobile, "the strip is below it on a phone");
  full(mac);
  await page.goto("/trips/1/sort?choice=maybe");
  const middle = async (what: Locator) => (({ y, height }) => y + height / 2)((await what.boundingBox())!);
  expect(Math.abs((await middle(page.getByText("Not sure", { exact: true }).first())) - (await middle(page.getByRole("button", { name: "Clear filters" }).first())))).toBeLessThan(2);
});

test("the filters stand beside the photos, never over them", async ({ page, mac, isMobile }) => {
  full(mac);
  await page.setViewportSize(isMobile ? { width: 852, height: 393 } : { width: 768, height: 1024 });
  await page.goto("/trips/1/grid");
  await press(page, "Filters");
  await expect.poll(async () => Math.max(...(await page.locator("[data-id]").evaluateAll((all) => all.map((e) => e.getBoundingClientRect().right))))).toBeLessThanOrEqual(page.viewportSize()!.width - (isMobile ? 280 : 340));
});

test("on a small phone on its side the last buttons can be read, and the last photos seen", async ({ page, mac, isMobile }) => {
  test.skip(!isMobile, "a Mac has room");
  full(mac);
  mac.items.slice(0, 3).forEach((m) => (m.votes = { 1: "maybe" }));
  mac.items.slice(3).forEach((m) => (m.votes = {}));
  await page.setViewportSize({ width: 568, height: 320 });
  await page.goto("/trips/1/compare");
  await press(page, "Skip");
  await expect(async () => {
    if (await page.getByText("That was the last pair").isHidden()) await press(page, "Skip");
    await expect(page.getByText("That was the last pair")).toBeVisible({ timeout: 500 });
  }).toPass();
  const panel = page.getByRole("button", { name: "Undo the last pair" }).locator("..");
  // The lines between them lie 1 px outside.
  expect(await panel.evaluate((e) => e.scrollHeight - e.clientHeight)).toBeLessThan(3);

  await page.goto("/trips/1/grid");
  await press(page, "Select");
  await press(page, /^Select all/);
  await page.evaluate(() => scrollTo(0, document.documentElement.scrollHeight));
  const last = page.locator("[data-id]").last();
  const bar = page.getByRole("button", { name: /^Collection/ });
  await expect.poll(async () => {
    const [photo, under] = [(await last.boundingBox())!, (await bar.boundingBox())!];
    return photo.y + photo.height > 40 && photo.y + photo.height <= under.y;
  }).toBe(true);
});

test("what isn't saved yet is said in full on the smallest phones", async ({ page, mac, isMobile }) => {
  test.skip(!isMobile, "a Mac has room");
  full(mac);
  await page.setViewportSize({ width: 568, height: 320 });
  await page.goto("/trips/1/sort");
  await card(page);
  mac.offline = true;
  await press(page, /^Album/);
  const said = page.getByText("Not saved yet, retrying").first();
  await said.waitFor();
  expect(await said.evaluate((e) => e.scrollWidth - e.clientWidth)).toBe(0);
});

test("a message about missed choices doesn't touch the first trip", async ({ page, mac }) => {
  await page.addInitScript((key) => localStorage.setItem(key, JSON.stringify([{ file: "P2.jpg", chose: "Share", why: "you cleared your choice on another device" }])), `trip-sorter:missed:${mac.me.id}`);
  await page.goto("/");
  const message = page.locator("[data-ground]", { hasText: "from this phone wasn't taken" });
  const [above, below] = [(await message.boundingBox())!, (await page.getByRole("link", { name: /Test trip/ }).boundingBox())!];
  expect(below.y - above.y - above.height).toBeGreaterThanOrEqual(12);
});

test("a button with many words stays within its panel", async ({ page, mac }) => {
  mac.trip.finished = true;
  mac.archives.archives = [{ id: 1, drive: "A", name: "Old photos", folder: "Trip archive/Test trip", connected: true, whole: true, files: 420, originals: true, archived_at: "2026-05-04T10:20:00", checked_at: null, damage: [], problems: [], away: { files: 400, bytes: 8e9, lost: 0, without: [], needed: true } }];
  mac.archives.offered = { source: 1, label: "Camera of Maximiliana-Alexandrina" };
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto("/trips/1/finish");
  const button = page.getByRole("button", { name: /^Get them from/ });
  await button.waitFor();
  const [inner, outer] = [(await button.boundingBox())!, (await button.locator("..").boundingBox())!];
  expect(inner.x + inner.width).toBeLessThanOrEqual(outer.x + outer.width + 0.5);
});

test("a notice on Finish stays within the page", async ({ page, mac }) => {
  done(mac);
  mac.sharesFolder = ["Grandparents’ golden wedding in Castellammare del Golfo"];
  await page.goto("/trips/1/finish");
  await page.getByText("have the same folder on this Mac").waitFor();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
});

test("the sharpest of many shots can be read", async ({ page, mac, isMobile }) => {
  test.skip(isMobile, "a phone shows two at a time");
  while (mac.items.length < 13) mac.items.push(mac.item(mac.items.length + 1));
  mac.items.forEach((m, i) => Object.assign(m, { group: 5, sharp: i === 2 ? 0.9 : 0.1 }));
  mac.groups = { 5: false };
  await page.goto("/trips/1/duplicates");
  const best = page.getByText("Sharpest");
  await best.waitFor();
  expect(await best.evaluate((e) => e.scrollWidth - e.clientWidth)).toBe(0);
});

test.describe("with the loupe", () => {
  test.use({ loupe: true });
  test("similar shots: nothing stands in the way of anything else", async ({ page, mac, isMobile }) => {
    full(mac);
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/trips/1/duplicates");
    await page.getByTestId("loupe").waitFor();
    await expectRoom(page, isMobile);
  });
});
