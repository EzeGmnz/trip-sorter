import type { Page } from "@playwright/test";
import type { Color } from "../lib/color";
import { card, drag, expect, test, type Mac } from "./mac";

/** Photos that are as hard to put text on as any can be. */
const HARD: Color[] = [
  [1, 0, 0],
  [0.97, 0.21, 110],
  [0.87, 0.29, 142],
  [0.9, 0.15, 195],
  [0.7, 0.32, 328],
  [0, 0, 0],
];
const paint = (mac: Mac, color: Color | null) => mac.items.forEach((m) => mac.change(m.id, { color }));

/** Every text on screen that can't be read well enough on the color behind it. */
const unreadable = (page: Page) =>
  page.evaluate(() => {
    const pen = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
    const over = (color: string, under: number[]) => {
      pen.fillStyle = `rgb(${under})`;
      pen.fillRect(0, 0, 1, 1);
      pen.fillStyle = color;
      pen.fillRect(0, 0, 1, 1);
      return [...pen.getImageData(0, 0, 1, 1).data.slice(0, 3)];
    };
    const bright = (rgb: number[]) => {
      const [r, g, b] = rgb.map((v) => (v / 255 <= 0.04045 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4));
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    return [...document.querySelectorAll<HTMLElement>("body *")].flatMap((e) => {
      const says = [...e.childNodes].some((n) => n.nodeType === Node.TEXT_NODE && n.textContent!.trim());
      if (!says || e.closest(":disabled, .visually-hidden, script, style") || !e.checkVisibility({ opacityProperty: true })) return [];
      const behind: string[] = [];
      for (let at: HTMLElement | null = e; at; at = at.parentElement) {
        // The mark of a switch lies under its text, next to it in the page.
        const under = at.previousElementSibling && getComputedStyle(at.previousElementSibling).position === "absolute" ? [at.previousElementSibling] : [];
        const colors = [at, ...under].map((one) => getComputedStyle(one).backgroundColor).filter((color) => color !== "rgba(0, 0, 0, 0)");
        behind.unshift(...colors.reverse());
        if (colors.some((color) => !color.startsWith("rgba"))) break;
      }
      const under = behind.reduce((sum, color) => over(color, sum), [255, 255, 255]);
      const [x, y] = [bright(over(getComputedStyle(e).color, under)), bright(under)];
      const ratio = (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
      return ratio < 4.5 ? [`${e.textContent!.trim().slice(0, 30)}: ${ratio.toFixed(2)}`] : [];
    });
  });

for (const color of [...HARD, null])
  test(`every page can be read around photos of ${color?.join(" ") ?? "a color that isn't known yet"}`, async ({ page, mac }) => {
    paint(mac, color);
    (["share", "album", "reject", "maybe"] as const).forEach((choice, i) => mac.change(i + 1, { votes: { 1: choice, 2: "album" } }));
    for (const id of [5, 6]) mac.change(id, { group: 5 });
    mac.groups = { 5: false };
    mac.parts = [{ id: 1, name: "Sintra" }];
    mac.splitting = { state: "done", error: "" };
    mac.addLook({ name: "Meadow" });
    mac.found = [{ id: 7, name: "", of: [1, 2] }, { id: 8, name: "Ana", of: [3] }];
    mac.finding = { state: "done", done: 6, total: 6, error: "" };
    mac.assistants.on = true;
    mac.change(1, { part: 1 });
    for (const path of ["/", "/trips/1", "/trips/1/sort", "/trips/1/grid", "/trips/1/duplicates", "/trips/1/compare", "/trips/1/parts", "/trips/1/clock", "/trips/1/finish", "/trips/1/look", "/trips/1/who", "/trips/1/add", "/people", "/assistants", "/trips/1/grid?photo=1"]) {
      await page.goto(path);
      await expect(page.locator(".loading")).toHaveCount(0);
      await expect(page.getByRole("main").locator("img, form, h2, .stack").filter({ visible: true }).first()).toBeVisible();
      expect(await unreadable(page), path).toEqual([]);
    }
  });

const surface = (page: Page) => page.getByRole("main").evaluate((e) => getComputedStyle(e).backgroundColor);

test("the page takes the color of each photo, also one that's only known later", async ({ page, mac }) => {
  mac.change(2, { color: [0.5, 0.12, 250] });
  await page.goto("/trips/1/sort");
  await expect(card(page)).toHaveAttribute("data-id", "1");
  const neutral = await surface(page);
  await page.keyboard.press("ArrowRight");
  await expect(card(page)).toHaveAttribute("data-id", "2");
  // It follows a moment after the photo, so it never holds up a swipe.
  await expect.poll(() => surface(page)).not.toBe(neutral);
  const blue = await surface(page);
  await page.keyboard.press("ArrowRight");
  await expect(card(page)).toHaveAttribute("data-id", "3");
  await expect.poll(() => surface(page)).toBe(neutral);
  mac.change(3, { color: [0.5, 0.12, 250] });
  await expect.poll(() => surface(page)).toBe(blue);
  await expect(card(page)).toHaveAttribute("data-id", "3");
});

test("more contrast gives black and white, whatever the photo", async ({ page, mac, browserName }) => {
  test.skip(browserName === "webkit", "Playwright can't ask WebKit for this");
  paint(mac, [0.5, 0.12, 250]);
  await page.emulateMedia({ contrast: "more" });
  await page.goto("/trips/1/sort");
  await expect(card(page)).toBeVisible();
  const [r, g, b] = (await surface(page)).match(/\d+/g)!.map(Number);
  expect([g, b]).toEqual([r, r]);
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("each choice is where its swipe goes, and undo is right above them", async ({ page, mac }) => {
    await page.goto("/trips/1/sort");
    await expect(card(page)).toBeVisible();
    const middle = async (name: string) => {
      const box = (await page.getByRole("button", { name, exact: true }).boundingBox())!;
      return { x: box.x + box.width / 2, y: box.y + box.height / 2, area: box.width * box.height, bottom: box.y + box.height, top: box.y };
    };
    const [no, maybe, share, album, undo] = [await middle("No"), await middle("Not sure"), await middle("Share"), await middle("Album"), await middle("Undo")];
    expect(no.x).toBeLessThan(share.x);
    expect(share.x).toBeLessThan(album.x);
    expect(share.y).toBeLessThan(maybe.y);
    expect(undo.bottom).toBeLessThanOrEqual(no.top);
    expect(no.top - undo.bottom).toBeLessThanOrEqual(12);
    // More than twice the 89 by 64 they had before.
    for (const { area } of [no, album]) expect(area).toBeGreaterThan(2 * 89 * 64);
    await drag(page, 220, 0);
    await page.getByRole("button", { name: "Undo" }).click();
    await expect.poll(() => mac.vote(1)).toBeNull();
    await expect(card(page)).toHaveAttribute("data-id", "1");
  });

  test("the choices are one quiet panel, and only what's chosen or swiped to is filled", async ({ page, mac }) => {
    mac.change(1, { color: [0.5, 0.12, 250], votes: { 1: "album" } });
    mac.change(2, { color: [0.5, 0.12, 250] });
    await page.goto("/trips/1/sort?choice=all&at=1");
    await expect(card(page)).toHaveAttribute("data-id", "1");
    const names = ["No", "Not sure", "Share", "Album"];
    const choice = (name: string) => page.getByRole("button", { name, exact: true });
    const look = (name: string) => choice(name).evaluate((e) => [getComputedStyle(e).backgroundColor, getComputedStyle(e).color, getComputedStyle(e.querySelector("svg")!).color]);
    // Asked each time, because the color of the photo comes in after the photo.
    const quiet = () => page.getByRole("link", { name: "Back to trip" }).evaluate((e) => getComputedStyle(e).backgroundColor);
    const filled = async () => {
      const [ground, ...looks] = await Promise.all([quiet(), ...names.map(look)]);
      return names.filter((_, i) => looks[i][0] !== ground);
    };
    await expect.poll(filled).toEqual(["Album"]);
    await expect(choice("Album")).toHaveAttribute("aria-pressed", "true");
    await expect.poll(async () => (await look("No"))[1]).toBe("rgb(255, 255, 255)");
    const [, words, icon] = await look("No");
    expect(icon).not.toBe(words);
    const [, dark, mark] = await look("Album");
    expect([dark, mark]).toEqual(["rgb(20, 20, 20)", "rgb(20, 20, 20)"]);

    const box = (await card(page).boundingBox())!;
    const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x - 150, y, { steps: 5 });
    await expect.poll(filled).toEqual(["No"]);
    await page.mouse.move(x, y, { steps: 5 });
    await expect.poll(filled).toEqual(["Album"]);
    await page.mouse.up();

    // A press fills it before anything is chosen.
    const share = (await choice("Share").boundingBox())!;
    await page.mouse.move(share.x + 10, share.y + 10);
    await page.mouse.down();
    expect(await filled()).toEqual(["Share", "Album"]);
    await page.mouse.up();
    await expect.poll(() => mac.vote(1)).toBe("share");
    await expect(card(page)).toHaveAttribute("data-id", "2");
    await page.mouse.move(0, 0);
    await expect.poll(filled).toEqual([]);
  });

  test("a finger never has less room on the choices than 120 px of panel, also just below it", async ({ page, mac }) => {
    for (const [width, height] of [[390, 844], [320, 568], [430, 932]]) {
      await page.setViewportSize({ width, height });
      await page.goto("/trips/1/sort");
      await expect(card(page)).toBeVisible();
      const panel = (await page.getByRole("group", { name: "Your choice" }).boundingBox())!;
      expect(panel.height).toBe(120);
      for (const [name, tall] of [["No", 120], ["Share", 59], ["Not sure", 59], ["Album", 120]] as const) expect((await page.getByRole("button", { name, exact: true }).boundingBox())!.height).toBeGreaterThanOrEqual(tall);
      const under = await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.closest("button")?.dataset.choice, [panel.x + 20, panel.y + panel.height + 6]);
      expect(under).toBe("reject");
    }
    expect(mac.requests).toEqual([]);
  });

  test("every control fits on the smallest phone, with everything a photo can say", async ({ page, mac }) => {
    await page.setViewportSize({ width: 320, height: 568 });
    mac.change(1, { w: 4000, h: 6000, soft: true, live: true, unsure: true, guessed: true, group: 5, votes: { 2: "album" } });
    mac.change(2, { group: 5 });
    await page.goto("/trips/1/sort");
    await expect(card(page)).toBeVisible();
    for (const name of ["No", "Not sure", "Share", "Album", "Undo", "Download photo", "Turn photo right", "Filters", "Show the whole photo"]) await expect(page.getByRole("button", { name, exact: true })).toBeInViewport({ ratio: 1 });
    // The notes scroll sideways when they don't fit, so none of them is lost.
    await page.getByRole("button", { name: "Choose frame" }).scrollIntoViewIfNeeded();
    // Browsers scroll by whole pixels, so a part of one can be missing.
    await expect(page.getByRole("button", { name: "Choose frame" })).toBeInViewport({ ratio: 0.99 });
  });
});

test("a phone on its side has room for every name, and nothing covers the end", async ({ page, mac }) => {
  await page.setViewportSize({ width: 667, height: 375 });
  mac.parts = [{ id: 1, name: "Black mountain" }];
  mac.change(1, { part: 1 });
  await page.goto("/trips/1/sort");
  for (const words of [page.getByRole("main").getByText("Black mountain"), page.getByRole("button", { name: "Not sure" })]) expect(await words.evaluate((e) => e.scrollWidth <= e.clientWidth)).toBe(true);
  for (const m of mac.items) mac.change(m.id, { votes: { 1: "album" } });
  await page.reload();
  const title = (await page.getByRole("heading", { name: "All sorted" }).boundingBox())!;
  const back = (await page.getByRole("link", { name: "Back to trip" }).boundingBox())!;
  expect(title.y).toBeGreaterThanOrEqual(back.y + back.height);
  const undo = (await page.getByRole("button", { name: "Undo" }).boundingBox())!;
  expect(undo.y + undo.height).toBeLessThanOrEqual(title.y);
});

test("on a Mac the choices stand at the side and a wide photo gets the rest", async ({ page, isMobile }) => {
  test.skip(isMobile, "For large screens");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/trips/1/sort");
  const photo = (await card(page).getByRole("img").boundingBox())!;
  const choices = (await page.getByRole("group", { name: "Your choice" }).boundingBox())!;
  expect(choices.x).toBeGreaterThanOrEqual(photo.x + photo.width);
  expect(photo.width).toBeGreaterThanOrEqual(1280);
  // A low window still shows all of it.
  await page.setViewportSize({ width: 1000, height: 600 });
  for (const name of ["No", "Not sure", "Share", "Album", "Undo", "Turn photo left", "Download photo"]) await expect(page.getByRole("button", { name, exact: true })).toBeInViewport({ ratio: 1 });
});

test("a button gets a step lighter under a pointer and another when pressed, without moving, and what's on is raised", async ({ page, mac, isMobile }) => {
  test.skip(isMobile, "Only a mouse hovers");
  await page.emulateMedia({ reducedMotion: "reduce" });
  mac.change(1, { color: [0.5, 0.12, 250] });
  await page.goto("/trips/1/sort");
  const filters = page.getByRole("button", { name: "Filters", exact: true });
  const look = () => filters.evaluate((e) => ({ light: getComputedStyle(e).backgroundColor.match(/\d+/g)!.reduce((sum, v) => sum + Number(v), 0), words: getComputedStyle(e).color, moved: getComputedStyle(e).transform, box: JSON.stringify(e.getBoundingClientRect()) }));
  await expect(card(page)).toBeVisible();
  const rest = await look();
  await filters.hover();
  await expect.poll(async () => (await look()).light).toBeGreaterThan(rest.light);
  const over = await look();
  await page.mouse.down();
  const pressed = await look();
  expect(pressed.light).toBeGreaterThan(over.light);
  await page.mouse.up();
  await page.mouse.move(0, 0);
  await expect(filters).toHaveAttribute("aria-expanded", "true");
  const on = await look();
  expect(on.light).toBeGreaterThan(over.light);
  for (const { words, moved } of [rest, over, pressed, on]) expect([words, moved]).toEqual(["rgb(255, 255, 255)", "none"]);
  expect([over.box, pressed.box]).toEqual([rest.box, rest.box]);
});

test("buttons that belong together are one panel that never runs off a small phone", async ({ page, mac }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  mac.trip.finished = true;
  for (const path of ["/people", "/trips/1/finish", "/trips/1/sort", "/trips/1/grid", "/trips/1/duplicates", "/trips/1/compare"]) {
    await page.goto(path);
    await expect(page.locator(".loading")).toHaveCount(0);
    for (const box of await page.locator(".panel > *, .actions > *").filter({ visible: true }).evaluateAll((all) => all.map((e) => e.getBoundingClientRect().toJSON()))) {
      expect(box.left, path).toBeGreaterThanOrEqual(0);
      expect(box.right, path).toBeLessThanOrEqual(320);
      expect(Math.min(box.width, box.height), path).toBeGreaterThanOrEqual(44);
    }
  }
});

test("the trip's one large button is always the next step", async ({ page, mac }) => {
  const next = page.getByRole("main").locator("a.primary");
  for (const id of [1, 2, 3, 4, 5, 6]) mac.change(id, { votes: { 1: id === 1 ? "maybe" : "album" } });
  await page.goto("/trips/1");
  await expect(next).toHaveText("Compare the not sure ones1");
  mac.change(1, { votes: { 1: "album" } });
  await page.reload();
  await expect(next).toHaveText("Finish the trip6 to keep");
  mac.trip.finished = true;
  await page.reload();
  await expect(next).toHaveText("Upload to Google Photos");
  await next.click();
  await expect(page.getByRole("heading", { name: "The folders are made" })).toBeVisible();
});

test("the list says what's left, and trips that aren't done come first", async ({ page, mac }) => {
  const trip = { total: 10, cover: null };
  await page.route("**/api/trips", (route) =>
    route.fulfill({
      json: {
        trips: [
          { id: 4, name: "Uploaded", left: 0, finished: true, ...trip, uploaded: true },
          { id: 3, name: "Done", left: 0, finished: true, ...trip },
          { id: 2, name: "Going on", left: 4, finished: false, ...trip },
          { id: 1, name: "All sorted", left: 0, finished: false, ...trip },
        ],
      },
    }),
  );
  await page.goto("/");
  await expect(page.getByRole("main").getByRole("listitem")).toHaveText([/Going on4 of 10 left to sort/, /All sorted10 items, all sorted/, /Uploaded10 items, in Google Photos/, /Done10 items, finished, not in Google Photos/]);
  expect(mac.requests).toEqual([]);
});

test.describe("the first time on a device", () => {
  test.use({ learned: false });

  test("nothing covers the lesson, and someone else's choice waits until it's over", async ({ page, mac }) => {
    mac.change(1, { soft: true, votes: { 2: "album" } });
    await page.goto("/trips/1/sort");
    await expect(page.getByRole("note", { name: "How to sort" })).toBeVisible();
    await expect(page.getByText("May be blurry")).toBeHidden();
    await expect(page.getByText("Alex", { exact: false })).toHaveCount(0);
    await page.getByRole("button", { name: "Got it" }).click();
    await expect(page.getByText("May be blurry")).toBeVisible();
    await expect(page.getByText("Alex: Album")).toBeAttached();
  });
});
