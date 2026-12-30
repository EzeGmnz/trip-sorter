import type { Locator, Page } from "@playwright/test";
import { expect, test, touches } from "./mac";

const PAGE = "/trips/1/share";
const tile = (page: Page, n: number) => page.getByTestId("tile").nth(n);
const labels = (page: Page) => page.getByTestId("tile").evaluateAll((all) => all.map((t) => Number(/P(\d)/.exec(t.getAttribute("aria-label")!)?.[1] ?? 0)));
const dialog = (page: Page) => page.getByRole("dialog");
const bodies = (mac: { sent: (path: string) => Record<string, unknown>[] }) => mac.sent("trips/1/share");
/** A phone shows one group of the editor at a time, and a Mac all of them. */
const group = async (page: Page, name: "Frame" | "Look and edit" | "Order") => {
  await expect(page.getByTestId("cropper").first()).toBeVisible();
  const tab = page.getByRole("group", { name: "What to change" }).getByRole("button", { name });
  if (await tab.isVisible()) await tab.click();
};
const near = (a: number, b: number, by = 1.5) => expect(Math.abs(a - b)).toBeLessThan(by);

test.beforeEach(({ mac }) => {
  mac.items.forEach((m) => mac.change(m.id, { votes: { 1: "share" }, face: null, taken: `2026-05-01T${10 + m.id}:00:00` }));
});

test("stories play by themselves, stop while held, and go on by tap and key", async ({ page }) => {
  await page.goto(PAGE);
  await page.getByRole("button", { name: "Play", exact: true }).click();
  await expect(dialog(page)).toHaveAccessibleName("Story 1 of 6");
  await expect(page.getByTestId("covered")).toBeVisible();
  await page.getByRole("button", { name: "Hide covered parts" }).click();
  await expect(page.getByTestId("covered")).toHaveCount(0);
  await expect(dialog(page)).toHaveAccessibleName("Story 2 of 6");
  const tap = page.getByRole("button", { name: "Next story" });
  const box = (await tap.boundingBox())!;
  await page.mouse.move(box.x + box.width * 0.8, box.y + box.height / 2);
  await page.mouse.down();
  await page.waitForTimeout(1700);
  const held = await dialog(page).getAttribute("aria-labelledby").then((id) => page.locator(`[id="${id}"]`).textContent());
  await page.waitForTimeout(1300);
  await expect(dialog(page)).toHaveAccessibleName(held!);
  await page.mouse.up();
  await page.getByRole("button", { name: "Pause" }).click();
  const now = Number(/\d/.exec(held!)![0]);
  await page.keyboard.press("ArrowLeft");
  await expect(dialog(page)).toHaveAccessibleName(`Story ${now - 1} of 6`);
  await tap.click({ position: { x: box.width * 0.8, y: box.height / 2 } });
  await expect(dialog(page)).toHaveAccessibleName(`Story ${now} of 6`);
  await tap.click({ position: { x: box.width * 0.1, y: box.height / 2 } });
  await expect(dialog(page)).toHaveAccessibleName(`Story ${now - 1} of 6`);
  // Stopped, so it stays.
  await page.waitForTimeout(1500);
  await expect(dialog(page)).toHaveAccessibleName(`Story ${now - 1} of 6`);
});

test("someone who wants less movement starts the stories themselves", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(PAGE);
  await page.getByRole("button", { name: "Play", exact: true }).click();
  await expect(dialog(page).getByRole("button", { name: "Play", exact: true })).toBeVisible();
  await page.waitForTimeout(1500);
  await expect(dialog(page)).toHaveAccessibleName("Story 1 of 6");
});

test("a photo moves with the pointer, stays where it's left, and goes back to automatic", async ({ page, mac }) => {
  await page.goto(PAGE);
  await tile(page, 1).click();
  const frame = page.getByTestId("cropper");
  const picture = frame.locator("img").first();
  const box = (await frame.boundingBox())!;
  const before = (await picture.boundingBox())!;
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 40, y, { steps: 4 });
  // Nothing is asked while it moves.
  expect(bodies(mac)).toEqual([]);
  // The first few pixels only decide that it's a drag.
  const during = (await picture.boundingBox())!;
  expect(during.x - before.x).toBeGreaterThan(20);
  await page.mouse.up();
  await expect.poll(() => bodies(mac).length).toBe(1);
  expect(bodies(mac)[0]).toMatchObject({ action: "crop", id: 2, where: "story", crop: { y: 0.5, z: 1, o: 1 } });
  near((await picture.boundingBox())!.x, during.x);
  await page.getByRole("button", { name: "Larger" }).click();
  await expect.poll(() => mac.crops.story[2]).toMatchObject({ z: 1.25 });
  // The keys do the same.
  await frame.focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("+");
  await expect.poll(() => mac.crops.story[2]).toMatchObject({ z: 1.5625 });
  await page.getByRole("button", { name: "All of it" }).click();
  await expect.poll(() => mac.crops.story[2]).toEqual({ whole: true });
  const whole = (await picture.boundingBox())!;
  near(whole.width, box.width);
  near(whole.y + whole.height / 2, y);
  await page.getByRole("button", { name: "Automatic" }).click();
  await expect.poll(() => mac.crops.story[2]).toBeUndefined();
  near((await picture.boundingBox())!.x, before.x);
  expect(mac.crops.feed).toEqual({});
});

test("the answer to one change never undoes the next, while that's still being made", async ({ page, mac }) => {
  await page.goto(PAGE);
  await tile(page, 1).click();
  const frame = page.getByTestId("cropper");
  const picture = frame.locator("img").first();
  let answer = () => {};
  const asked = new Promise<void>((go) => (answer = go));
  await page.route("**/api/trips/1/share", async (route) => {
    if (route.request().method() === "POST") await asked;
    await route.fallback();
  });
  await page.getByRole("button", { name: "Larger" }).click();
  const box = (await frame.boundingBox())!;
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 40, y, { steps: 4 });
  const during = (await picture.boundingBox())!;
  const answered = page.waitForResponse((r) => r.url().endsWith("/trips/1/share") && r.request().method() === "POST");
  answer();
  await (await answered).finished();
  await page.waitForTimeout(150);
  near((await picture.boundingBox())!.x, during.x);
  await page.mouse.up();
  await expect.poll(() => bodies(mac).length).toBe(2);
  near((await picture.boundingBox())!.x, during.x);
  expect(mac.crops.story[2]).toMatchObject({ z: 1.25 });
});

test("two fingers zoom around what's between them", async ({ page, mac, browserName }) => {
  test.skip(browserName !== "chromium", "Real touches only work in Chrome");
  await page.goto(PAGE);
  await tile(page, 0).click();
  const box = (await page.getByTestId("cropper").boundingBox())!;
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
  const touch = await touches(page);
  await touch("touchStart", [[x - 30, y]]);
  await touch("touchMove", [[x - 30, y], [x + 30, y]]);
  await touch("touchMove", [[x - 60, y], [x + 60, y]]);
  await touch("touchEnd", []);
  await expect.poll(() => mac.crops.story[1]).toMatchObject({ x: 0.5, y: 0.5, z: 2 });
});

test("several photos share a story, with layouts, lines and places to change", async ({ page, mac }) => {
  await page.goto(PAGE);
  await page.getByRole("button", { name: "Put photos in one story" }).click();
  const pick = (n: number) => dialog(page).getByRole("button", { name: `P${n}.jpg` });
  await expect(dialog(page).getByText("Pick 2, 3, 4 or 6")).toBeVisible();
  for (const n of [4, 2, 5, 1, 6]) await pick(n).click();
  await expect(page.getByRole("button", { name: "5 don't fit in one story" })).toBeDisabled();
  await pick(1).click();
  await pick(6).click();
  await page.getByRole("button", { name: "Put 3 in one story" }).click();
  await expect(dialog(page)).toHaveAccessibleName("Story 2 of 4");
  // Wide photos, so they lose the least on top of each other.
  await expect.poll(() => mac.stories?.map((s) => [s.photos, s.layout])).toEqual([[[1], ""], [[4, 2, 5], "rows-1-1-1"], [[3], ""], [[6], ""]]);
  await page.getByRole("button", { name: "Rows of one, two" }).click();
  await expect.poll(() => mac.stories![1].layout).toBe("rows-1-2");

  const lines = page.getByRole("separator");
  await expect(lines).toHaveCount(2);
  const canvas = (await page.getByTestId("canvas").boundingBox())!;
  const line = (await lines.first().boundingBox())!;
  await page.mouse.move(line.x + line.width / 2, line.y + line.height / 2);
  await page.mouse.down();
  await page.mouse.move(line.x + line.width / 2, line.y + line.height / 2 - canvas.height * 0.1, { steps: 4 });
  await page.mouse.up();
  await expect.poll(() => mac.stories![1].lines!.bands[0]).toBeCloseTo(0.5, 1);
  await lines.nth(1).focus();
  await page.keyboard.press("ArrowRight");
  await expect.poll(() => mac.stories![1].lines!.cells[1]).toEqual([0.52, 0.48]);

  await page.getByRole("button", { name: "Space between" }).click();
  await expect.poll(() => mac.stories![1].gap).toBe(false);
  await page.getByRole("button", { name: "Swap", exact: true }).click();
  await page.getByRole("button", { name: /^Swap with .*P5\.jpg$/ }).click();
  await expect.poll(() => mac.stories![1].photos).toEqual([5, 2, 4]);
  await group(page, "Order");
  await page.getByRole("button", { name: "On its own" }).click();
  await expect.poll(() => mac.stories!.map((s) => s.photos)).toEqual([[1], [5, 2], [4], [3], [6]]);
  expect(mac.stories![1].gap).toBe(false);
});

test("the order changes by dragging and with buttons, and both views follow", async ({ page, mac }) => {
  await page.goto(PAGE);
  await expect(tile(page, 0)).toBeVisible();
  const [from, to] = [(await tile(page, 3).boundingBox())!, (await tile(page, 0).boundingBox())!];
  await page.mouse.move(from.x + 40, from.y + 60);
  await page.mouse.down();
  await page.mouse.move(to.x + 40, to.y + 60, { steps: 6 });
  await page.mouse.up();
  await expect.poll(() => mac.stories?.map((s) => s.photos[0])).toEqual([4, 1, 2, 3, 5, 6]);
  expect(await labels(page)).toEqual([4, 1, 2, 3, 5, 6]);
  // Letting go doesn't open it.
  await expect(dialog(page)).toHaveCount(0);
  await tile(page, 0).click();
  await group(page, "Order");
  await page.getByRole("button", { name: "Later", exact: true }).click();
  await expect(dialog(page)).toHaveAccessibleName("Story 2 of 6");
  await expect.poll(() => mac.stories?.map((s) => s.photos[0])).toEqual([1, 4, 2, 3, 5, 6]);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Put them back" }).click();
  await expect.poll(() => mac.stories).toBeUndefined();
  await expect.poll(() => labels(page)).toEqual([1, 2, 3, 4, 5, 6]);
});

test("holding a tile with a finger picks it up, and swiping over them scrolls", async ({ page, mac, browserName }) => {
  test.skip(browserName !== "chromium", "Real touches only work in Chrome");
  await page.goto(PAGE);
  await expect(tile(page, 0)).toBeVisible();
  const [a, b] = [(await tile(page, 0).boundingBox())!, (await tile(page, 2).boundingBox())!];
  const touch = await touches(page);
  await touch("touchStart", [[a.x + 40, a.y + 60]]);
  await touch("touchMove", [[b.x + 40, b.y + 60]]);
  await touch("touchEnd", []);
  expect(mac.stories).toBeUndefined();
  await touch("touchStart", [[a.x + 40, a.y + 60]]);
  await page.waitForTimeout(400);
  await touch("touchMove", [[a.x + 60, a.y + 60]]);
  await touch("touchMove", [[b.x + 40, b.y + 60]]);
  await touch("touchEnd", []);
  await expect.poll(() => mac.stories?.map((s) => s.photos[0])).toEqual([2, 3, 1, 4, 5, 6]);
});

test("posts with several photos, the feed and the profile", async ({ page, mac }) => {
  mac.change(6, { kind: "video", w: 1920, h: 1080, seconds: 8 });
  await page.goto(PAGE);
  await page.getByRole("button", { name: /^Feed/ }).click();
  await expect(tile(page, 5)).toHaveAccessibleName(/Reel/);
  await page.getByRole("button", { name: "Put photos in one post" }).click();
  await expect(dialog(page).getByRole("button", { name: "P6.jpg" })).toHaveCount(0);
  for (const n of [3, 4, 1]) await dialog(page).getByRole("button", { name: `P${n}.jpg` }).click();
  await page.getByRole("button", { name: "Put 3 in one post" }).click();
  await expect.poll(() => mac.posts).toEqual([[3, 4, 1], [2], [5], [6]]);
  await group(page, "Order");
  await page.getByRole("button", { name: "Photo later" }).click();
  await expect.poll(() => mac.posts![0]).toEqual([4, 3, 1]);
  await page.getByRole("button", { name: "Close" }).click();

  await page.getByRole("button", { name: "See it" }).click();
  const post = page.getByRole("article", { name: "Post 1" });
  await expect(post.getByText("1/3")).toBeVisible();
  await post.getByRole("button", { name: "The next one" }).click();
  await expect(post.getByText("2/3")).toBeVisible();
  await page.getByRole("button", { name: "Profile", exact: true }).click();
  const grid = dialog(page).getByRole("listitem");
  await expect(grid).toHaveCount(4);
  // The last post is the first one there, and it's cut at 3:4.
  const cell = (await grid.first().boundingBox())!;
  near(cell.width / cell.height, 0.75, 0.01);
  await expect(grid.first().locator("img")).toHaveAttribute("src", /\/files\/6\//);
});

test("a video is a reel and a story, moved in each, and says how its copy is made", async ({ page, mac }) => {
  mac.change(1, { kind: "video", w: 1920, h: 1080, seconds: 3 });
  const clip = { id: 1, file: "P1.jpg", seconds: 90, size: [1080, 1920] as [number, number], hdr: true, can_hdr: true, fast: false, slow: false, stories: 2, says: ["becomes 2 stories, because one has 60 seconds at most"] };
  mac.instagram.clips = [clip];
  await page.goto(PAGE);
  await expect(tile(page, 0)).toContainText("2 stories");
  await expect(page.getByText("6 items in the feed and 7 stories.")).toBeVisible();
  await tile(page, 0).click();
  await expect(page.getByText("It becomes 2 stories, because one has 60 seconds at most.")).toBeVisible();
  await page.getByRole("button", { name: "Larger" }).click();
  await expect.poll(() => mac.crops.story[1]).toMatchObject({ z: 1.25 });
  await page.getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: "Play", exact: true }).click();
  await expect(page.getByText(/copy (stays that way|is HDR)/)).toBeVisible();
  await page.getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: /^Feed/ }).click();
  await expect(tile(page, 0)).toHaveAccessibleName(/Reel/);
  await tile(page, 0).click();
  await page.getByRole("button", { name: "All of it" }).click();
  await expect.poll(() => mac.crops.feed[1]).toEqual({ whole: true });

  // Normal colors and slow motion are chosen in Finish.
  mac.instagram.clips = [{ ...clip, hdr: false, slow: true, fast: true, stories: 1, says: [] }];
  await page.reload();
  await tile(page, 0).click();
  await expect(page.getByText("It's in slow motion, without sound. Its copy gets normal colors, as chosen in Finish.")).toBeVisible();
});

test("photos that belong together are only suggested", async ({ page, mac }) => {
  mac.change(2, { taken: "2026-05-01T12:00:00" });
  mac.change(3, { taken: "2026-05-01T12:04:00" });
  await page.goto(PAGE);
  const idea = page.getByRole("region", { name: "Suggestion" });
  await expect(idea).toContainText("These 2 belong together");
  expect(bodies(mac)).toEqual([]);
  await idea.getByRole("button", { name: "Put together" }).click();
  await expect.poll(() => mac.stories?.map((s) => s.photos)).toEqual([[1], [2, 3], [4], [5], [6]]);
});

test("a change that can't be saved is taken back", async ({ page, mac }) => {
  await page.goto(PAGE);
  await tile(page, 0).click();
  mac.shareRevision = 7;
  await group(page, "Order");
  await page.getByRole("button", { name: "Later", exact: true }).click();
  await expect(page.getByText("This was just changed on another device.")).toBeVisible();
  await expect(dialog(page)).toHaveAccessibleName("Story 1 of 6");
});

test("finishing again is offered when only the arrangement changed", async ({ page, mac }) => {
  mac.trip.finished = true;
  await page.goto(PAGE);
  await tile(page, 0).click();
  await page.getByRole("button", { name: "All of it" }).click();
  await page.getByRole("button", { name: "Close" }).click();
  await page.getByRole("link", { name: "Go to Finish" }).click();
  await expect(page.getByText("Share is out of date.")).toBeVisible();
  await page.getByRole("button", { name: "Finish again" }).click();
  await expect(page.getByText("Share is out of date.")).toHaveCount(0);
});

test("others only look, and not before they've chosen themselves", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  await page.goto(PAGE);
  await expect(page.getByText("once you've chosen for every photo")).toBeVisible();
  await expect(page.getByTestId("tile")).toHaveCount(0);
  mac.items.forEach((m) => mac.change(m.id, { votes: { ...m.votes, 2: "album" } }));
  await page.reload();
  await tile(page, 1).click();
  await expect(dialog(page)).toHaveAccessibleName("Story 2 of 6");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Put photos in one story" })).toHaveCount(0);
});

test("the feed and the stories each get their own choice from what's shared", async ({ page, mac }) => {
  await page.goto(PAGE);
  await page.getByRole("radio", { name: "Feed 6" }).or(page.getByRole("button", { name: "Feed 6" })).first().click();
  await expect(page.getByText("All 6 you marked Share are in the feed.")).toBeVisible();
  await page.getByRole("button", { name: "Choose photos" }).click();
  const all = dialog(page).getByRole("listitem");
  await expect(all).toHaveCount(6);
  await expect(dialog(page).getByRole("button", { name: "Use these" })).toBeDisabled();
  await all.nth(1).getByRole("button").click();
  await all.nth(4).getByRole("button").click();
  await all.nth(5).getByRole("button").click();
  await all.nth(5).getByRole("button").click();
  await expect(dialog(page).getByText("2 of 6")).toBeVisible();
  // The button is always there, however many photos there are.
  await expect(dialog(page).getByRole("button", { name: "Use 2 items" })).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await dialog(page).getByRole("button", { name: "Use 2 items" }).click();
  await expect(page.getByText("2 of the 6 you marked Share are in the feed.")).toBeVisible();
  expect(await labels(page)).toEqual([2, 5]);
  expect(bodies(mac).at(-1)).toEqual({ action: "pick", where: "feed", ids: [2, 5], seen: 0 });

  // One more can go from where it's open, and the other choices stay as they were.
  await tile(page, 0).click();
  await group(page, "Order");
  await page.getByRole("button", { name: "Leave out of the feed" }).click();
  await expect(dialog(page)).toHaveAccessibleName("Post 1 of 1");
  expect(bodies(mac).at(-1)).toEqual({ action: "pick", where: "feed", ids: [5], seen: 1 });
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Choose photos" }).click();
  await expect(dialog(page).locator("[aria-pressed=true]")).toHaveCount(1);
  await dialog(page).getByRole("button", { name: "Pick all" }).click();
  await dialog(page).getByRole("button", { name: "Use 6 items" }).click();
  await expect(page.getByText("All 6 you marked Share are in the feed.")).toBeVisible();
  expect(bodies(mac).at(-1)).toMatchObject({ ids: null });
});

test("Photoshop puts presets on the photos that show, and they appear by themselves", async ({ page, mac }) => {
  mac.looks = [{ ...mac.looks[0], id: 90, key: "abc", name: "Soft evening", takes: "adobe" }];
  mac.items.forEach((m) => mac.change(m.id, { file: `P${m.id}.NEF`, look: { id: 90, strength: 70, own: true, key: "abc", tone: null, trim: null } }));
  mac.photoshop = "Something is open in Photoshop. Save and close it there, then try again.";
  await page.goto(PAGE);
  await expect(page.getByText("Some photos show without their Lightroom preset. Something is open in Photoshop.")).toBeVisible();
  // It isn't asked again and again meanwhile.
  await page.waitForTimeout(500);
  expect(mac.requests.filter((r) => r.path.endsWith("/develop"))).toHaveLength(1);
  mac.photoshop = "";
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(tile(page, 0).getByTestId("look")).toBeVisible();
  await expect(tile(page, 0).getByTestId("look")).toHaveAttribute("src", /made=1/);
  await expect(tile(page, 5).getByTestId("look")).toHaveCSS("opacity", "0.7");
  await expect(page.getByText(/without their Lightroom preset|still editing/)).toHaveCount(0);
  await expect(page.getByText("Photoshop is done.")).toBeVisible();
  // Each once, also for the other places that show them.
  await page.getByRole("button", { name: "Choose photos" }).click();
  await expect(dialog(page).getByRole("listitem").nth(2).getByTestId("look")).toBeVisible();
  // The first is whichever picture the browser missed first.
  const [first, ...rest] = mac.requests.filter((r) => r.path.endsWith("/develop")).map((r) => r.path);
  const all = mac.items.map((m) => `media/${m.id}/develop`);
  expect(all).toContain(first);
  expect(rest.sort()).toEqual(all.sort());
});

test("an open photo gets its look, light and crop there, and comes back to its story", async ({ page, mac }) => {
  mac.addLook({ name: "Gold" });
  await page.goto(PAGE);
  // With a key, because Safari doesn't focus what's clicked.
  await tile(page, 1).press("Enter");
  await expect(dialog(page)).toHaveAccessibleName("Story 2 of 6");
  const photo = page.getByRole("group", { name: "Photo", exact: true });
  await group(page, "Look and edit");
  for (const one of await photo.getByRole("button").all()) expect((await one.boundingBox())!.height).toBeGreaterThanOrEqual(44);

  await photo.getByRole("button", { name: "Look" }).click();
  await expect(dialog(page)).toHaveAccessibleName("Choose a look");
  // Keys for the stories do nothing behind it.
  await page.keyboard.press("PageDown");
  await page.getByRole("radio", { name: "Gold" }).click();
  await page.getByRole("button", { name: "Use this look" }).click();
  await expect(dialog(page)).toHaveAccessibleName("Story 2 of 6");
  expect(mac.sent("trips/1/look")).toMatchObject([{ ids: [2], look: 1 }]);
  await expect(page.getByTestId("cropper").getByTestId("look")).toBeVisible();

  // What was moved in the frame was moved on the whole photo, so cropping it goes back to automatic.
  await group(page, "Frame");
  await page.getByRole("button", { name: "Larger" }).click();
  await expect.poll(() => mac.crops.story[2]).toMatchObject({ z: 1.25 });
  await group(page, "Look and edit");
  await photo.getByRole("button", { name: "Edit" }).click();
  await page.getByRole("slider", { name: "Brightness" }).fill("40");
  await page.getByRole("button", { name: "Crop", exact: true }).click();
  await page.getByRole("radio", { name: "1:1" }).click();
  await page.getByRole("button", { name: "Save" }).click();
  await expect(dialog(page)).toHaveAccessibleName("Story 2 of 6");
  expect(mac.sent("trips/1/adjust")).toMatchObject([{ ids: [2], tone: { brightness: 40 } }]);
  await expect.poll(() => page.getByTestId("cropper").evaluate((e) => [...e.querySelectorAll("span")].some((s) => getComputedStyle(s).filter.includes("url")))).toBe(true);
  await group(page, "Frame");
  await expect(page.getByRole("button", { name: "Automatic" })).toHaveAttribute("aria-pressed", "true");

  await group(page, "Look and edit");
  await photo.getByRole("button", { name: "Open in" }).click();
  await expect(dialog(page).getByRole("button", { name: "Lightroom" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveAccessibleName("Story 2 of 6");
  // And the keyboard is where it was.
  await expect(photo.getByRole("button", { name: "Open in" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
  await expect(tile(page, 1)).toBeFocused();
});

test("a photo that's edited after finishing says to finish again", async ({ page, mac }) => {
  mac.trip.finished = true;
  mac.items.forEach((m) => mac.change(m.id, { made: ["share", m.o, m.frame, ""] }));
  await page.goto(PAGE);
  await expect(tile(page, 0)).toBeVisible();
  await expect(page.getByRole("link", { name: "Go to Finish" })).toHaveCount(0);
  await tile(page, 1).click();
  await group(page, "Look and edit");
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await page.getByRole("slider", { name: "Brightness" }).fill("40");
  await page.getByRole("button", { name: "Save" }).click();
  await page.getByRole("button", { name: "Close", exact: true }).click();
  await expect(page.getByText("1 item changed since you finished. Finish again to update them.")).toBeVisible();
});

test("the feed gets closer to a picture, on its real photos before it's used, and one photo can stay as it is", async ({ page, mac }) => {
  mac.trip.finished = true;
  mac.change(6, { kind: "video", seconds: 3 });
  await page.goto(PAGE);
  await page.getByRole("button", { name: /^Feed/ }).click();
  await page.getByRole("button", { name: "Match a picture" }).click();
  await expect(dialog(page)).toHaveAccessibleName("Match the feed");
  await dialog(page).getByRole("list", { name: "From this trip" }).getByRole("button", { name: /P2/ }).click();
  const slider = (name: string) => dialog(page).getByRole("slider", { name });
  // Glow and grain start where the picture has them.
  await expect(slider("Strength")).toHaveValue("100");
  await expect(slider("Glow")).toHaveValue("20");
  await expect(slider("Grain")).toHaveValue("10");
  await expect(dialog(page).getByText("Videos get its light and colors. Their copies have no glow, grain or HDR.")).toBeVisible();
  const matched = dialog(page).getByTestId("matched");
  await expect(matched).toHaveCount(6);
  await slider("Strength").fill("60");
  await expect.poll(() => mac.shown).toContain("1 60 20 10");
  await expect.poll(() => mac.shown).toContain("6 60 0 0");
  // Trying one makes no videos.
  expect(mac.played).toEqual([]);
  await dialog(page).getByRole("button", { name: "Before" }).click();
  await expect(matched).toHaveCount(0);
  await dialog(page).getByRole("button", { name: "Before" }).click();
  // One can stay as it is right here.
  const third = dialog(page).getByRole("button", { name: /^Leave .*P3\.jpg as it is$/ });
  await expect(matched).toHaveCount(6);
  await third.click();
  await expect(third).toHaveAttribute("aria-pressed", "true");
  await expect(matched).toHaveCount(5);
  // Nothing's saved until it's used.
  expect(bodies(mac)).toEqual([]);
  await dialog(page).getByRole("button", { name: "Use it for the feed" }).click();
  await expect.poll(() => bodies(mac)).toEqual([{ action: "match", where: "feed", seen: 0, match: { ref: "2".padStart(24, "0"), strength: 60, glow: 20, grain: 10, out: [3] } }]);
  await expect(page.getByRole("img", { name: "The feed is matched to this picture" })).toBeVisible();
  await expect(tile(page, 0).getByTestId("matched")).toHaveCSS("opacity", "1");
  await expect(tile(page, 5).getByTestId("matched")).toHaveCount(1);
  await expect.poll(() => mac.played).toEqual(["6 60 0 0"]);
  await expect(page.getByText("Finish again to update them.")).toBeVisible();

  await expect(tile(page, 2).getByTestId("matched")).toHaveCount(0);

  await tile(page, 0).click();
  await group(page, "Look and edit");
  const match = dialog(page).getByRole("button", { name: "Match", exact: true });
  await expect(match).toHaveAttribute("aria-pressed", "true");
  await match.click();
  await expect(match).toHaveAttribute("aria-pressed", "false");
  await expect(page.getByTestId("cropper").getByTestId("matched")).toHaveCount(0);
  expect(bodies(mac).at(-1)).toEqual({ action: "leave", id: 1, where: "feed", out: true, seen: 1 });
  await page.keyboard.press("Escape");
  await expect(tile(page, 0).getByTestId("matched")).toHaveCount(0);
  await expect(tile(page, 1).getByTestId("matched")).toHaveCount(1);

  // The stories have their own.
  await page.getByRole("button", { name: /^Stories/ }).click();
  await expect(page.getByTestId("matched")).toHaveCount(0);
  await page.getByRole("button", { name: "Match a picture" }).click();
  await dialog(page).getByRole("list", { name: "Used before" }).getByRole("button").first().click();
  await expect(dialog(page).getByRole("button", { name: "Use it for the stories" })).toBeVisible();
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: /^Feed/ }).click();
  await page.getByRole("button", { name: "Change the match" }).click();
  await expect(dialog(page).getByText("2 photos stay as they are.")).toBeVisible();
  await dialog(page).getByRole("button", { name: "Take it off" }).click();
  await expect(page.getByTestId("matched")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Match a picture" })).toBeVisible();
  expect(bodies(mac).at(-1)).toMatchObject({ action: "match", where: "feed", match: null });
});

test("the copy of the video that's open is made next", async ({ page, mac }) => {
  for (const id of [1, 2, 3]) mac.change(id, { kind: "video", w: 1080, h: 1920, seconds: 60 });
  mac.references = [{ ref: "2".padStart(24, "0"), glow: 0, grain: 0, gone: false, made: 1 }];
  const match = { ref: mac.references[0].ref, strength: 80, glow: 0, grain: 0, out: [] };
  mac.matches = { story: match, feed: match };
  // It's HDR, but never plays that way here, so the Mac doesn't make that copy before the others.
  mac.instagram.clips = [{ id: 1, file: "P1.jpg", seconds: 60, size: [1080, 1920], hdr: true, can_hdr: true, fast: false, slow: false, stories: 1, says: [] }];
  const hdr: string[] = [];
  page.on("request", (r) => r.url().includes("/hdr") && hdr.push(r.url()));
  mac.copies = "being made";
  await page.goto(PAGE);
  await expect.poll(() => mac.played).toEqual(["1 80 0 0"]);
  await page.getByRole("button", { name: "Play", exact: true }).click();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await expect(dialog(page).getByText("Story 3 of")).toBeAttached();
  mac.copies = "made";
  await expect(dialog(page).locator("video")).toHaveCount(1);
  // The first one was needed too, so it was finished. A video asks once more to play it.
  await expect.poll(() => [...new Set(mac.played)]).toEqual(["1 80 0 0", "3 80 0 0", "2 80 0 0"]);
  expect(hdr).toEqual([]);
});

test("a matched video plays once its copy is there, says so when there's none, and can stay as it is", async ({ page, mac }) => {
  mac.change(1, { kind: "video", w: 1080, h: 1920, seconds: 60 });
  mac.instagram.clips = [{ id: 1, file: "P1.jpg", seconds: 60, size: [1080, 1920], hdr: true, can_hdr: true, fast: false, slow: false, stories: 1, says: [] }];
  mac.references = [{ ref: "2".padStart(24, "0"), glow: 20, grain: 10, gone: false, made: 1 }];
  mac.matches = { story: { ref: mac.references[0].ref, strength: 80, glow: 30, grain: 0, out: [] } };
  mac.copies = "being made";
  await page.goto(PAGE);
  await expect(tile(page, 0).getByTestId("matched")).toHaveCSS("opacity", "1");
  const play = () => page.getByRole("button", { name: "Play", exact: true }).click();
  const video = dialog(page).locator("video");
  await play();
  // Its picture stays, and not the video in its old colors.
  await expect(dialog(page).getByText("It's getting ready to play.")).toBeVisible();
  await expect(video).toHaveCount(0);
  // HDR is only for a copy that isn't matched.
  await expect(dialog(page).getByText("HDR")).toHaveCount(0);
  mac.copies = "made";
  await expect(video).toHaveCount(1);
  await expect(dialog(page).getByText("It's getting ready to play.")).toHaveCount(0);
  expect(new Set(mac.played)).toEqual(new Set(["1 80 0 0"]));

  mac.copies = "none";
  await page.reload();
  await play();
  await expect(dialog(page).getByText("It plays without its match here.")).toBeVisible();
  await page.keyboard.press("Escape");

  await tile(page, 0).click();
  await group(page, "Look and edit");
  await dialog(page).getByRole("button", { name: "Match", exact: true }).click();
  await expect(page.getByTestId("cropper").getByTestId("matched")).toHaveCount(0);
  expect(bodies(mac).at(-1)).toMatchObject({ action: "leave", id: 1, where: "story", out: true });
  await group(page, "Frame");
  await expect(dialog(page).getByText(/copy (stays that way|is HDR)/)).toBeVisible();
});

test("a picture from this phone or computer is sent as it is, and one that can't be opened says so", async ({ page, mac }) => {
  await page.goto(PAGE);
  await page.getByRole("button", { name: "Match a picture" }).click();
  const input = dialog(page).getByLabel("Picture", { exact: true });
  mac.unreadable = true;
  await input.setInputFiles({ name: "notes.jpg", mimeType: "image/jpeg", buffer: Buffer.from("not a picture") });
  await expect(dialog(page).getByText("That picture can't be opened.")).toBeVisible();
  mac.unreadable = false;
  await input.setInputFiles({ name: "like.jpg", mimeType: "image/jpeg", buffer: Buffer.from("anything the Mac can open") });
  await expect(dialog(page).getByRole("slider", { name: "Strength" })).toBeVisible();
  await expect(dialog(page).getByTestId("matched").first()).toHaveCSS("opacity", "1");
  expect(mac.references).toHaveLength(1);
});

test("a picture that's gone and a match changed on another device say so", async ({ page, mac }) => {
  const kept = { ref: "3".padStart(24, "0"), glow: 0, grain: 0, gone: true, made: 1 };
  mac.references = [kept];
  mac.matches = { story: { ref: kept.ref, strength: 100, glow: 0, grain: 0, out: [] } };
  await page.goto(PAGE);
  await expect(page.getByText("matched to is gone")).toBeVisible();
  await expect(page.getByTestId("matched")).toHaveCount(0);
  mac.shareRevision += 1;
  await page.getByRole("button", { name: "Take it off" }).click();
  await expect(page.getByText("changed on another device")).toBeVisible();
  await expect(page.getByText("matched to is gone")).toBeVisible();
  await page.getByRole("button", { name: "Take it off" }).click();
  await expect(page.getByText("matched to is gone")).toHaveCount(0);
});

test("a photo that waits for its preset shows as it is, and matched once Photoshop is done", async ({ page, mac }) => {
  mac.looks = [{ ...mac.looks[0], id: 90, key: "abc", name: "Soft evening", takes: "adobe" }];
  mac.change(1, { file: "P1.NEF", look: { id: 90, strength: 100, own: true, key: "abc", tone: null, trim: null } });
  mac.references = [{ ref: "3".padStart(24, "0"), glow: 0, grain: 0, gone: false, made: 1 }];
  mac.matches = { story: { ref: mac.references[0].ref, strength: 100, glow: 0, grain: 0, out: [] } };
  await page.goto(PAGE);
  await expect(tile(page, 0).getByTestId("matched")).toHaveCSS("opacity", "1");
  expect(mac.developed.size).toBe(1);
  await expect(page.getByText("Photoshop is done.")).toBeVisible();
});

test("pictures that nobody waits for anymore aren't asked for to the end", async ({ page, mac, browserName }) => {
  test.skip(browserName === "webkit", "Safari loads a picture to the end, also when it's gone from the page");
  mac.references = [{ ref: "3".padStart(24, "0"), glow: 0, grain: 0, gone: false, made: 1 }];
  mac.matches = { feed: { ref: mac.references[0].ref, strength: 100, glow: 0, grain: 0, out: [] } };
  // The Mac takes forever for one strength.
  await page.route(/match-.*strength=95/, () => {});
  const dropped = new Set<string>();
  page.on("requestfailed", (r) => dropped.add(r.url()));
  const waiting = new Set<string>();
  page.on("request", (r) => r.url().includes("strength=95") && waiting.add(r.url()));
  await page.goto(PAGE);
  await page.getByText(/^Feed 6/).click();
  await page.getByRole("button", { name: "Change the match" }).click();
  const strength = dialog(page).getByRole("slider", { name: "Strength" });
  await strength.fill("95");
  await expect.poll(() => waiting.size).toBeGreaterThan(0);
  await strength.fill("60");
  await expect.poll(() => [...waiting].filter((url) => !dropped.has(url))).toEqual([]);
  await expect(dialog(page).getByTestId("matched").first()).toHaveAttribute("src", /strength=60/);
});

test("a look is as sharp as the photo under it, wherever that's shown", async ({ page, mac }) => {
  mac.addLook({ name: "Gold" });
  mac.items.forEach((m) => mac.change(m.id, { look: { id: 1, strength: 100, own: true, key: "k1", tone: null, trim: null } }));
  await page.goto(PAGE);
  await page.getByText(/^Feed 6/).click();
  const wide = (picture: Locator) => picture.evaluate((e: HTMLImageElement) => ({ is: e.currentSrc, least: e.getBoundingClientRect().width * Math.min(devicePixelRatio, 2), all: e.srcset.split(", ").map((one) => ({ src: new URL(one.split(" ")[0], location.href).href, w: parseInt(one.split(" ")[1]) })) }));
  const enough = async (picture: Locator) => {
    await expect(picture).toBeVisible();
    const { is, least, all } = await wide(picture);
    const { w } = all.find((one) => one.src === is)!;
    // A phone takes a little less than each of its pixels, and nothing is larger than the largest.
    expect(w).toBeGreaterThanOrEqual(Math.min(0.69 * least, all.at(-1)!.w));
    return is;
  };
  await enough(tile(page, 0).getByTestId("look"));
  await page.getByRole("button", { name: "See it" }).click();
  expect(await enough(dialog(page).getByTestId("look").first())).not.toContain("-small");

  // And matched to a picture.
  mac.references = [{ ref: "3".padStart(24, "0"), glow: 0, grain: 0, gone: false, made: 1 }];
  mac.matches = { feed: { ref: mac.references[0].ref, strength: 100, glow: 0, grain: 0, out: [] } };
  await page.reload();
  await page.getByText(/^Feed 6/).click();
  await enough(tile(page, 0).getByTestId("matched"));
  await page.getByRole("button", { name: "See it" }).click();
  expect(await enough(dialog(page).getByTestId("matched").first())).not.toContain("small=1");
});

test("it opens where it was left, on the feed or the stories", async ({ page }) => {
  await page.goto(PAGE);
  await page.getByRole("button", { name: /^Feed/ }).click();
  await page.goto("/trips/1");
  await page.goto(PAGE);
  await expect(page.getByRole("button", { name: /^Feed/ })).toHaveAttribute("aria-pressed", "true");
  await expect(tile(page, 0)).toHaveAccessibleName(/^Post 1/);
});

test("the editor says what's changed where, and the photo stays in its place", async ({ page, mac }) => {
  await page.setViewportSize({ width: 390, height: 664 });
  mac.references = [{ ref: "3".padStart(24, "0"), glow: 0, grain: 0, gone: false, made: 1 }];
  mac.matches = { feed: { ref: mac.references[0].ref, strength: 100, glow: 0, grain: 0, out: [] } };
  mac.posts = [[1, 2, 3], [4], [5], [6]];
  await page.goto(PAGE);
  await page.getByRole("button", { name: /^Feed/ }).click();
  await tile(page, 1).click();
  const places = [];
  for (const [name, button] of [["Frame", "Automatic"], ["Look and edit", "Edit"], ["Order", "Leave out of the feed"]] as const) {
    await group(page, name);
    // Its panel may cut off part of a pixel.
    await expect(dialog(page).getByRole("button", { name: button, exact: true })).toBeInViewport({ ratio: 0.95 });
    places.push(JSON.stringify(await page.getByTestId("cropper").boundingBox()));
  }
  expect(new Set(places).size).toBe(1);
  // It has at least half of the screen.
  expect((await page.getByTestId("cropper").boundingBox())!.height).toBeGreaterThan(332);
  await group(page, "Look and edit");
  await expect(dialog(page).getByText("Look and Edit change Album too, Match only the feed.")).toBeVisible();
  // The next photo is on the same group.
  await page.getByRole("button", { name: "The next post" }).or(page.getByRole("button", { name: /^Next/ })).first().click();
  await expect(dialog(page)).toHaveAccessibleName("Post 3 of 4");
  await expect(dialog(page).getByRole("button", { name: "Edit", exact: true })).toBeVisible();
});

test("while the Mac still makes the pictures it says so, and nothing moves", async ({ page, mac }) => {
  mac.references = [{ ref: "3".padStart(24, "0"), glow: 0, grain: 0, gone: false, made: 1 }];
  mac.matches = { feed: { ref: mac.references[0].ref, strength: 100, glow: 0, grain: 0, out: [] } };
  await page.goto(PAGE);
  await page.getByRole("button", { name: /^Feed/ }).click();
  await page.getByRole("button", { name: "Change the match" }).click();
  const first = dialog(page).getByTestId("matched").first();
  await expect(first).toHaveCSS("opacity", "1");
  const says = dialog(page).getByText("Matching the photos");
  await expect(says).toBeHidden();
  const before = await first.boundingBox();
  let go = () => {};
  const held = new Promise<void>((done) => (go = done));
  await page.route(/match-.*strength=40/, async (route) => {
    await held;
    await route.fallback();
  });
  await dialog(page).getByRole("slider", { name: "Strength" }).fill("40");
  await expect(says).toBeVisible();
  expect(await first.boundingBox()).toEqual(before);
  go();
  await expect(says).toBeHidden();
});
