import { card, drag, expect, test, touches } from "./mac";

const at = (id: number) => ({ "data-id": String(id) });

async function expectCard(page: Parameters<typeof card>[0], id: number) {
  await expect(card(page)).toHaveAttribute("data-id", at(id)["data-id"]);
}

async function middle(page: Parameters<typeof card>[0]) {
  const box = (await card(page).boundingBox())!;
  return [Math.round(box.x + box.width / 2), Math.round(box.y + box.height / 2)];
}

test("dragging in each direction makes a choice", async ({ page, mac }) => {
  await page.goto("/trips/1");
  await page.getByRole("link", { name: "Start sorting" }).click();
  await expectCard(page, 1);
  await drag(page, 220, 10);
  await expectCard(page, 2);
  await drag(page, 0, -260);
  await expectCard(page, 3);
  await drag(page, 10, 260);
  await expectCard(page, 4);
  await drag(page, -220, 0);
  await expectCard(page, 5);
  await expect(page.getByText("4 of 6 sorted")).toBeVisible();
  await expect.poll(() => [1, 2, 3, 4].map((id) => mac.vote(id))).toEqual(["album", "share", "maybe", "reject"]);
});

test("a drag shows where it leads, and a small one springs back", async ({ page, mac }) => {
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  const box = (await card(page).boundingBox())!;
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 180, y, { steps: 5 });
  await expect(page.getByTestId("hint")).toHaveText("Album");
  await page.mouse.move(x + 20, y, { steps: 5 });
  await expect(page.getByTestId("hint")).toBeHidden();
  await page.waitForTimeout(150);
  await page.mouse.up();
  await expectCard(page, 1);
  await expect(card(page)).toHaveCSS("transform", "none");
  expect(mac.requests).toEqual([]);
});

test.describe("by touch", () => {
  test.use({ hasTouch: true });

  test.beforeEach(async ({ page }) => {
    await page.goto("/trips/1/sort");
    await expectCard(page, 1);
  });

  test("a flick is enough, also when the phone is busy and gets to it late", async ({ page, mac }) => {
    const touch = await touches(page);
    const [x, y] = await middle(page);
    // Made 10 ms apart, and each only arrives after more than the time a flick is measured over.
    const began = Date.now();
    await touch("touchStart", [[x, y]], began);
    for (const n of [1, 2, 3]) {
      await page.waitForTimeout(120);
      await touch("touchMove", [[x, y - 20 * n]], began + 10 * n);
    }
    await page.waitForTimeout(120);
    await touch("touchEnd", [], began + 40);
    await expectCard(page, 2);
    await expect.poll(() => mac.vote(1)).toBe("share");
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
  });

  test("a pinch zooms and never swipes", async ({ page, mac }) => {
    const touch = await touches(page);
    const [x, y] = await middle(page);
    // The first finger already moved enough to look like a swipe.
    await touch("touchStart", [[x, y]]);
    await touch("touchMove", [[x + 40, y]]);
    await touch("touchStart", [
      [x + 40, y],
      [x - 40, y],
    ]);
    await touch("touchMove", [
      [x + 90, y],
      [x - 90, y],
    ]);
    await touch("touchMove", [
      [x + 130, y],
      [x - 130, y],
    ]);
    await expect(page.getByTestId("zoomed")).toBeVisible();
    await expect(page.getByTestId("hint")).toBeHidden();
    // One finger lifts and the other flies off to the side.
    await touch("touchEnd", [[x + 130, y]]);
    await touch("touchMove", [[x - 60, y]]);
    await touch("touchEnd", []);
    await expectCard(page, 1);
    await expect(page.getByTestId("zoomed")).toBeVisible();

    // Pinched back to the whole photo.
    await touch("touchStart", [
      [x + 140, y],
      [x - 140, y],
    ]);
    await touch("touchMove", [
      [x + 20, y],
      [x - 20, y],
    ]);
    await touch("touchEnd", [[x + 20, y]]);
    await touch("touchMove", [[x + 160, y]]);
    await touch("touchEnd", []);
    await expect(page.getByTestId("zoomed")).toBeHidden();
    await expectCard(page, 1);
    expect(mac.requests).toEqual([]);
  });

  test("a double tap zooms and one finger then pans", async ({ page, mac }) => {
    const touch = await touches(page);
    const [x, y] = await middle(page);
    const tap = async () => {
      await touch("touchStart", [[x, y]]);
      await touch("touchEnd", []);
    };
    await tap();
    await tap();
    const photo = page.getByTestId("zoomed").locator("img").first();
    await expect(photo).toBeVisible();
    // A single tap would have zoomed out again by now.
    await page.waitForTimeout(400);
    const before = (await photo.boundingBox())!;
    await touch("touchStart", [[x, y]]);
    await touch("touchMove", [[x + 30, y]]);
    await touch("touchMove", [[x + 60, y]]);
    await touch("touchEnd", []);
    await expect.poll(async () => Math.round((await photo.boundingBox())!.x - before.x)).toBe(60);
    await expectCard(page, 1);
    await tap();
    await tap();
    await expect(page.getByTestId("zoomed")).toBeHidden();
    expect(mac.requests).toEqual([]);
  });

  test("the left edge is left to Safari's swipe back", async ({ page, mac }) => {
    const touch = await touches(page);
    const [, y] = await middle(page);
    await touch("touchStart", [[6, y]]);
    for (const x of [80, 160, 240]) await touch("touchMove", [[x, y]]);
    await touch("touchEnd", []);
    await page.waitForTimeout(300);
    await expectCard(page, 1);
    expect(mac.requests).toEqual([]);
  });

  test("turning the phone mid-drag puts the photo back", async ({ page, mac }) => {
    const touch = await touches(page);
    const [x, y] = await middle(page);
    await touch("touchStart", [[x, y]]);
    await touch("touchMove", [[x + 60, y]]);
    await touch("touchMove", [[x + 150, y]]);
    await expect(page.getByTestId("hint")).toHaveText("Album");
    await page.setViewportSize({ width: 844, height: 390 });
    await expect(page.getByTestId("hint")).toBeHidden();
    await touch("touchEnd", []);
    await page.waitForTimeout(300);
    await expectCard(page, 1);
    await expect(card(page)).toHaveCSS("transform", "none");
    expect(mac.requests).toEqual([]);
  });
});

for (const [what, event] of [
  ["switching apps", "blur"],
  ["locking the phone", "visibilitychange"],
]) {
  test(`${what} mid-drag puts the photo back`, async ({ page, mac }) => {
    await page.goto("/trips/1/sort");
    await expectCard(page, 1);
    const [x, y] = await middle(page);
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 180, y, { steps: 4 });
    await expect(page.getByTestId("hint")).toHaveText("Album");
    await page.evaluate((name) => {
      if (name === "blur") return window.dispatchEvent(new Event("blur"));
      Object.defineProperty(document, "hidden", { configurable: true, value: true });
      document.dispatchEvent(new Event("visibilitychange"));
    }, event);
    await expect(page.getByTestId("hint")).toBeHidden();
    await page.mouse.move(x + 220, y);
    await page.mouse.up();
    await page.waitForTimeout(300);
    await expectCard(page, 1);
    await expect(card(page)).toHaveCSS("transform", "none");
    expect(mac.requests).toEqual([]);
  });
}

test("a video stops when its card or the page is left", async ({ page, mac }) => {
  for (const id of [1, 2]) mac.change(id, { kind: "video", seconds: 9 });
  await page.addInitScript(() => {
    const playing = new Set<string>();
    Object.assign(window, { playing });
    HTMLMediaElement.prototype.play = function () {
      playing.add(this.getAttribute("aria-label")!);
      return Promise.resolve();
    };
    HTMLMediaElement.prototype.pause = function () {
      playing.delete(this.getAttribute("aria-label")!);
    };
  });
  const playing = () => page.evaluate(() => [...(window as unknown as { playing: Set<string> }).playing]);
  await page.goto("/trips/1/sort");
  await expect.poll(playing).toEqual(["Video, Fri 1 May 10:00, P1.jpg"]);
  await page.keyboard.press("ArrowRight");
  await expect.poll(playing).toEqual(["Video, Fri 1 May 10:00, P2.jpg"]);
  await page.getByRole("link", { name: "Back to trip" }).click();
  await expect(page.getByRole("link", { name: "Keep sorting" })).toBeVisible();
  expect(await playing()).toEqual([]);
  await page.goBack();
  await expect.poll(playing).toEqual(["Video, Fri 1 May 10:00, P2.jpg"]);
});

test("choosing while a photo is still turning keeps both", async ({ page, mac }) => {
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  await page.keyboard.press("r");
  await page.keyboard.press("ArrowRight");
  await expectCard(page, 2);
  await expect.poll(() => [mac.vote(1), mac.items[0].v]).toEqual(["album", 2]);
  await expectCard(page, 2);
  await expect(page.getByText("1 of 6 sorted")).toBeVisible();
});

test("fast repeated keys each count once", async ({ page, mac }) => {
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  for (const key of ["ArrowRight", "ArrowLeft", "ArrowUp", "ArrowDown", "ArrowRight", "ArrowLeft"]) await page.keyboard.press(key);
  await expect(page.getByRole("heading", { name: "All sorted" })).toBeVisible();
  for (let i = 0; i < 6; i++) await page.keyboard.press("z");
  await expectCard(page, 1);
  await expect.poll(() => mac.items.filter((m) => mac.vote(m.id)).length).toBe(0);
});

test("undo comes back to the whole photo, not the zoom it was left in", async ({ page }) => {
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  await page.keyboard.press("Space");
  await expect(page.getByTestId("zoomed")).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expectCard(page, 2);
  await page.keyboard.press("z");
  await expectCard(page, 1);
  await expect(page.getByTestId("zoomed")).toBeHidden();
});

test("a photo that fails to load offers a retry, and sorting goes on", async ({ page, mac }) => {
  mac.broken.add(1);
  await page.goto("/trips/1/sort");
  await expect(card(page).getByText("This one didn't load")).toBeVisible();
  mac.broken.clear();
  await card(page).getByRole("button", { name: "Try again" }).click();
  await expect(card(page).getByText("This one didn't load")).toBeHidden();
  await expect(card(page).getByRole("img")).toHaveJSProperty("complete", true);
  await expectCard(page, 1);
});

test("a choice made in another tab or on another device shows up", async ({ page, mac, context }) => {
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  const other = await context.newPage();
  await mac.connect(other);
  await other.goto("/trips/1/sort");
  await expectCard(other, 1);
  await other.keyboard.press("ArrowRight");
  await expectCard(page, 2);
  // Without coming back to the page, and only by asking what changed.
  const asked: string[] = [];
  page.on("request", (r) => r.url().includes("/api/") && asked.push(new URL(r.url()).pathname));
  mac.change(2, { votes: { 1: "album" } });
  await expectCard(page, 3);
  expect(new Set(asked)).toEqual(new Set(["/api/trips/1/changes"]));
});

test("comparing similar shots comes back to the same place", async ({ page, mac }) => {
  for (const id of [3, 4]) mac.change(id, { group: 6 });
  mac.groups = { 6: false };
  await page.goto("/trips/1");
  await page.getByRole("link", { name: "Start sorting" }).click();
  await expectCard(page, 1);
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await expectCard(page, 3);
  await page.getByRole("link", { name: "2 similar" }).click();
  await expect(page.getByRole("heading", { name: "Similar" })).toBeVisible();
  await page.getByRole("button", { name: "Back to sorting" }).click();
  await expectCard(page, 3);
  await page.getByRole("link", { name: "2 similar" }).click();
  await expect(page.getByRole("button", { name: "Keep P3.jpg" })).toBeVisible();
  await page.keyboard.press("1");
  await page.getByRole("button", { name: "Keep 1, reject 1" }).click();
  await expectCard(page, 5);
  await expect(page.getByText("4 of 6 sorted")).toBeVisible();
  // Undo takes back the set first, then the choices made before the detour.
  await page.keyboard.press("z");
  await expectCard(page, 3);
  await expect.poll(() => [mac.vote(3), mac.vote(4)]).toEqual([null, null]);
  await page.keyboard.press("z");
  await expectCard(page, 2);
  await page.goBack();
  await expect(page.getByRole("link", { name: "Keep sorting" })).toBeVisible();
});

test.describe("the first time on a device", () => {
  test.use({ learned: false });

  test("the lesson goes away for good after one key, which still counts", async ({ page, mac }) => {
    await page.goto("/trips/1/sort");
    await expect(page.getByRole("note", { name: "How to sort" })).toBeVisible();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("note", { name: "How to sort" })).toBeHidden();
    await expectCard(page, 2);
    await expect.poll(() => mac.vote(1)).toBe("album");
    await page.reload();
    await expectCard(page, 2);
    await expect(page.getByRole("note", { name: "How to sort" })).toBeHidden();
  });

  test("a tap or opening filters ends the lesson without zooming", async ({ page }) => {
    const lesson = page.getByRole("note", { name: "How to sort" });
    await page.goto("/trips/1/sort");
    await expect(lesson).toBeVisible();
    await page.getByRole("button", { name: /^Filter/ }).click();
    await expect(lesson).toBeHidden();
    await page.keyboard.press("Escape");
    const [x, y] = await middle(page);
    await page.mouse.click(x, y - 90);
    await expect(lesson).toBeHidden();
    await expect(page.locator("img[src*='/full']")).toHaveCount(0);
    await expectCard(page, 1);
  });

  test("the lesson lets swipes through and can be dismissed", async ({ page }) => {
    await page.goto("/trips/1/sort");
    await page.getByRole("button", { name: "Got it" }).click();
    await expect(page.getByRole("note", { name: "How to sort" })).toBeHidden();
    await page.evaluate(() => localStorage.clear());
    await page.reload();
    await expect(page.getByRole("note", { name: "How to sort" })).toBeVisible();
    const [x, y] = await middle(page);
    await page.mouse.move(x, y - 90);
    await page.mouse.down();
    await page.mouse.move(x - 220, y - 90, { steps: 6 });
    await page.mouse.up();
    await expectCard(page, 2);
    await expect(page.getByRole("note", { name: "How to sort" })).toBeHidden();
  });
});

test("arrow keys choose and Z takes it back", async ({ page, mac }) => {
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  await page.keyboard.press("ArrowRight");
  await expectCard(page, 2);
  await page.keyboard.press("ArrowUp");
  await expectCard(page, 3);
  await page.keyboard.press("z");
  await expectCard(page, 2);
  await page.keyboard.press("Meta+z");
  await expectCard(page, 1);
  await expect.poll(() => [mac.vote(1), mac.vote(2)]).toEqual([null, null]);
  await expect(page.getByText("0 of 6 sorted")).toBeVisible();
});

test("Space zooms to the subject and loads the full photo only then", async ({ page }) => {
  const full: string[] = [];
  page.on("request", (r) => r.url().includes("/full") && full.push(r.url()));
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  await page.waitForTimeout(300);
  expect(full).toEqual([]);
  await page.keyboard.press("Space");
  await expect(page.getByTestId("zoomed")).toBeVisible();
  await expect.poll(() => full.length).toBe(1);
  await page.getByTestId("zoomed").click();
  await expect(page.getByTestId("zoomed")).toBeHidden();
});

test("votes made offline wait, survive a reload and are sent later", async ({ page, mac }) => {
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  await page.waitForTimeout(500);
  mac.offline = true;
  await page.keyboard.press("ArrowRight");
  await expectCard(page, 2);
  await page.keyboard.press("ArrowLeft");
  await expectCard(page, 3);
  await expect(page.getByText("Not saved yet, retrying")).toBeVisible();
  expect(mac.vote(1)).toBeNull();

  // The first list after coming back still lacks these votes, and must not bring the photos back.
  mac.offline = false;
  await page.route("**/vote", (route) => route.abort());
  await page.reload();
  await expectCard(page, 3);
  await expect(page.getByText("2 of 6 sorted")).toBeVisible();
  await page.unroute("**/vote");
  await expect.poll(() => [mac.vote(1), mac.vote(2)]).toEqual(["album", "reject"]);
  await expect(page.getByText("Not saved yet, retrying")).toBeHidden();
});

test("turning a guessed photo offers to fix the next ones", async ({ page, mac }) => {
  for (const id of [1, 2, 3]) mac.change(id, { guessed: true });
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  await page.keyboard.press("r");
  await page.getByRole("button", { name: "Also fix the next photos" }).click();
  await expect(page.getByText("Turned 2 more photos")).toBeVisible();
  expect(mac.sent("media/rotate")).toEqual([{ ids: [1], turns: 1 }]);
  expect(mac.sent("media/1/rotate")).toEqual([{ turns: 1, earlier: false }]);
});

test("quick turns each count, and the photo stays among the ones to check", async ({ page, mac }) => {
  for (const id of [2, 4]) mac.change(id, { guessed: true, unsure: true });
  await page.goto("/trips/1/sort?unsure=1");
  await expectCard(page, 2);
  await expect(page.getByRole("button", { name: "Confirm rotation" })).toBeVisible();
  await page.keyboard.press("r");
  await page.keyboard.press("r");
  await page.keyboard.press("Shift+R");
  await expect.poll(() => mac.sent("media/rotate").map((b) => b.turns)).toEqual([1, 1, 3]);
  await expectCard(page, 2);
  await page.keyboard.press("ArrowRight");
  await expectCard(page, 4);
});

test("another person's choice shows only after making your own", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  mac.change(1, { votes: { 1: "reject" } });
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  await expect(page.getByText("Sam: No")).toBeHidden();
  await page.keyboard.press("ArrowRight");
  await expectCard(page, 2);
  await page.getByRole("button", { name: "Filters" }).click();
  await expect(page.getByLabel("Videos")).toBeVisible();
  await expect(page.getByLabel("We disagree")).toBeHidden();
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: "Back to trip" }).click();
  await page.getByRole("link", { name: /Grid/ }).click();
  await page.getByRole("button", { name: "Photo P1.jpg, Album" }).click();
  await expect(page.getByRole("dialog").getByText("Sam: No")).toBeVisible();
});

test("the end says what to do next", async ({ page, mac }) => {
  mac.items.forEach((m) => mac.change(m.id, { votes: { 1: m.id === 1 ? "maybe" : "album" } }));
  await page.goto("/trips/1/sort");
  await expect(page.getByRole("heading", { name: "All sorted" })).toBeVisible();
  await expect(page.getByText("You're keeping 5 of 6.")).toBeVisible();
  // The next step is the first and largest, and the choices don't stay behind with nothing to choose for.
  await expect(page.getByRole("main").getByRole("link").filter({ hasNotText: /^$/ }).first()).toHaveAccessibleName("Compare the not sure ones 1");
  await expect(page.getByRole("link", { name: "Finish the trip" })).toBeVisible();
  await expect(page.getByRole("group", { name: "Your choice" })).toHaveCount(0);
});

test("the strip goes to another part of the trip", async ({ page, mac }) => {
  mac.items = Array.from({ length: 30 }, (_, i) => mac.item(i + 1, { taken: `2026-05-0${1 + Math.floor(i / 10)}T10:00:${String(i).padStart(2, "0")}` }));
  mac.change(16, { votes: { 1: "album" } });
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  const strip = page.getByRole("slider", { name: "Place in the trip" });
  const box = (await strip.boundingBox())!;
  const x = (share: number) => box.x + box.width * share;
  await page.mouse.move(x(0.2), box.y + 4);
  await page.mouse.down();
  await page.mouse.move(x(0.516), box.y + 4, { steps: 4 });
  await expect(page.getByTestId("aim")).toHaveText("Sat 2 May, 16 of 30");
  await expectCard(page, 1);
  await page.mouse.up();
  await expect(page.getByTestId("aim")).toBeHidden();
  // 16 already has a choice, so the nearest one that doesn't comes up. The arrow keys still choose.
  await expectCard(page, 15);
  await page.keyboard.press("ArrowRight");
  await expectCard(page, 17);
  await expect.poll(() => mac.vote(15)).toBe("album");
  await strip.focus();
  await page.keyboard.press("PageDown");
  await expectCard(page, 21);
  await page.keyboard.press("PageUp");
  await expectCard(page, 11);
  await page.keyboard.press("End");
  await expectCard(page, 30);
  await page.keyboard.press("ArrowLeft");
  await expectCard(page, 29);
  await expect.poll(() => mac.requests.length).toBe(1);
});

test("photos that arrive while sorting don't take the place of the one on screen", async ({ page, mac }) => {
  mac.items = [mac.item(5), mac.item(6)];
  await page.goto("/trips/1/sort");
  await expectCard(page, 5);
  mac.items.push(mac.item(1));
  await page.waitForTimeout(2100);
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.getByText("0 of 3 sorted")).toBeVisible();
  await expectCard(page, 5);
  for (const id of [6, 1]) {
    await page.keyboard.press("ArrowRight");
    await expectCard(page, id);
  }
});

test("sorting starts on the first photos while the rest are made", async ({ page, mac }) => {
  const all = mac.items;
  mac.items = [];
  mac.jobs = [{ id: 1, kind: "analyze", state: "running", done: 0, total: 6, message: "", error: "", result: {} }];
  await page.goto("/trips/1");
  await expect(page.getByText("You can start sorting in a moment")).toBeVisible();
  mac.items = all.slice(0, 2);
  mac.jobs[0].done = 3;
  await page.getByRole("link", { name: "Start sorting" }).click();
  await expectCard(page, 1);
  await expect(page.getByText("0 of 2 sorted")).toBeVisible();
  mac.items = all;
  await expect(page.getByText("0 of 6 sorted")).toBeVisible();
  await expectCard(page, 1);
});

/** How the photo on screen is drawn: which version, and how far it's turned. */
const drawn = (page: Parameters<typeof card>[0]) =>
  card(page)
    .locator("img")
    .evaluateAll((all) =>
      all
        .filter((i) => getComputedStyle(i).opacity !== "0" && !(i as HTMLImageElement).src.includes("/thumb"))
        .map((i) => `${new URL((i as HTMLImageElement).src).searchParams.get("v")} ${(i as HTMLElement).style.transform.match(/rotate\((-?\d+)deg/)?.[1] ?? 0}`),
    );

test("a photo turns on screen at once, and quick presses add up", async ({ page, mac }) => {
  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  await page.route("**/api/media/rotate", async (route) => {
    await held;
    await route.fallback();
  });
  const right = page.getByRole("button", { name: "Turn photo right" });
  const left = page.getByRole("button", { name: "Turn photo left" });
  for (const button of [right, left]) {
    const box = (await button.boundingBox())!;
    expect(Math.min(box.width, box.height)).toBeGreaterThanOrEqual(48);
    // Well clear of the choices, which are below, or above it on a Mac.
    const choices = (await page.getByRole("group", { name: "Your choice" }).boundingBox())!;
    expect(Math.max(choices.y - box.y - box.height, box.y - choices.y - choices.height)).toBeGreaterThanOrEqual(40);
  }
  for (const button of [right, right, right, left]) await button.click();
  // The Mac hasn't answered any of them.
  expect(await drawn(page)).toEqual(["1 180"]);
  expect(mac.items[0].v).toBe(1);
  answer();
  await expect.poll(() => drawn(page)).toEqual(["5 0"]);
  expect(mac.sent("media/rotate").map((b) => b.turns)).toEqual([1, 1, 1, 3]);
  expect(mac.items[0].o).toBe(3);
});

test("a turn that isn't saved is turned back, and says so", async ({ page, mac }) => {
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  let n = 0;
  await page.route("**/api/media/rotate", (route) => (n++ ? route.fallback() : route.fulfill({ status: 500, json: { error: "Disk full" } })));
  await page.keyboard.press("r");
  await page.keyboard.press("r");
  await expect(page.getByRole("alert").filter({ hasText: "That turn wasn't saved. Disk full" })).toBeVisible();
  await expect.poll(() => drawn(page)).toEqual(["2 0"]);
  expect(mac.items[0].o).toBe(6);
  await page.unroute("**/api/media/rotate");
  await page.route("**/api/media/rotate", (route) => route.abort());
  await page.keyboard.press("Shift+R");
  await expect(page.getByRole("alert").filter({ hasText: "Can't reach your Mac" })).toBeVisible();
  await expect.poll(() => drawn(page)).toEqual(["2 0"]);
});

test("a phone gets the smaller picture, and its thumbnail until that's there", async ({ page, isMobile }) => {
  test.skip(!isMobile, "For phones");
  const asked: string[] = [];
  page.on("request", (r) => r.url().includes("/files/") && asked.push(new URL(r.url()).pathname));
  let arrive = () => {};
  const held = new Promise<void>((resolve) => (arrive = resolve));
  await page.route("**/files/1/phone*", async (route) => {
    await held;
    await route.fallback();
  });
  await page.goto("/trips/1/sort");
  await expect(card(page).locator("img[src*='/files/1/thumb']")).toHaveJSProperty("complete", true);
  // The ones after the next wait for the one on screen.
  await page.waitForTimeout(300);
  expect(asked).not.toContain("/files/3/phone");
  arrive();
  await expect(card(page).locator("img[src*='/thumb']")).toHaveCount(0);
  await expect.poll(() => asked).toContain("/files/3/phone");
  expect(asked.filter((path) => path.endsWith("/view"))).toEqual([]);
});
