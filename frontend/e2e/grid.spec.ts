import type { Page } from "@playwright/test";
import { expect, test } from "./mac";

const tile = (page: Page, id: number) => page.getByRole("button", { name: new RegExp(`^(Photo|Video) P${id}\\.jpg`) });

test("opens a photo where the choice can change, and Back closes it", async ({ page, mac, isMobile }) => {
  await page.goto("/trips/1");
  await page.getByRole("link", { name: "Grid" }).click();
  await tile(page, 2).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Album", exact: true }).click();
  await expect.poll(() => mac.vote(2)).toBe("album");
  await page.keyboard.press("ArrowRight");
  await expect(dialog.getByText("P3.jpg").last()).toBeVisible();
  await page.goBack();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("heading", { name: "Grid" })).toBeVisible();
  // Safari doesn't focus a button that's tapped, but this focus is ours.
  if (!isMobile) await expect(tile(page, 3)).toBeFocused();
  await tile(page, 1).click();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await page.goBack();
  await expect(page.getByRole("link", { name: "Keep sorting" })).toBeVisible();
});

test("many photos at once, with one undo", async ({ page, mac }) => {
  mac.change(2, { votes: { 1: "maybe" } });
  mac.change(4, { votes: { 1: "album" } });
  await page.goto("/trips/1/grid");
  await page.getByRole("button", { name: "Select", exact: true }).click();
  await expect(page.getByText("0 selected")).toBeVisible();
  await tile(page, 1).click();
  await tile(page, 4).click({ modifiers: ["Shift"] });
  await expect(page.getByText("4 selected")).toBeVisible();
  await tile(page, 3).click();
  await expect(page.getByText("3 selected")).toBeVisible();
  await page.getByRole("button", { name: "Album", exact: true }).click();
  // Photo 4 already was, so it isn't part of the change or of the undo.
  await expect(page.getByText("2 items marked Album")).toBeVisible();
  await expect.poll(() => [1, 2, 3, 4].map((id) => mac.vote(id))).toEqual(["album", "album", null, "album"]);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect.poll(() => [1, 2, 3, 4].map((id) => mac.vote(id))).toEqual([null, "maybe", null, "album"]);
  await expect(page.getByRole("button", { name: "Undo" })).toBeHidden();

  // Closing the bar doesn't take the way back with it, however many steps it is.
  for (const choice of ["No", "Share"]) {
    await page.getByRole("button", { name: "Select all 6" }).click();
    await page.getByRole("button", { name: choice, exact: true }).click();
    await page.getByRole("button", { name: "Done" }).click();
    await page.getByRole("button", { name: "Select", exact: true }).click();
  }
  await page.getByRole("button", { name: "Done" }).click();
  await page.getByRole("button", { name: "Undo" }).click();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect.poll(() => [1, 2, 3, 4].map((id) => mac.vote(id))).toEqual([null, "maybe", null, "album"]);
});

test("a whole day, inside a filter", async ({ page, mac }) => {
  for (const id of [4, 5, 6]) mac.change(id, { taken: `2026-05-02T10:00:0${id}` });
  await page.goto("/trips/1/grid?choice=todo");
  await page.getByRole("button", { name: "Select", exact: true }).click();
  await page.getByRole("button", { name: "Select day" }).last().click();
  await expect(page.getByText("3 selected")).toBeVisible();
  await page.getByRole("button", { name: "No", exact: true }).click();
  await expect(tile(page, 5)).toBeHidden();
  await expect(page.getByText("3 items marked No")).toBeVisible();
  await expect.poll(() => [4, 5, 6].map((id) => mac.vote(id))).toEqual(["reject", "reject", "reject"]);
  // Undone from the keyboard, and back in the filtered list.
  await page.keyboard.press("z");
  await expect(tile(page, 5)).toBeVisible();
  await expect.poll(() => [4, 5, 6].map((id) => mac.vote(id))).toEqual([null, null, null]);
  await page.getByRole("button", { name: "Select day" }).first().click();
  await page.getByRole("button", { name: "Share", exact: true }).click();
  await page.getByRole("button", { name: "Done" }).click();
  await expect(page.getByText("Selected", { exact: false })).toBeHidden();
  await expect.poll(() => mac.vote(1)).toBe("share");
});

test("a bulk change made offline is kept and sent later", async ({ page, mac }) => {
  await page.goto("/trips/1/grid");
  await page.getByRole("button", { name: "Select", exact: true }).click();
  await page.keyboard.press("Meta+a");
  await expect(page.getByText("6 selected")).toBeVisible();
  mac.offline = true;
  await page.getByRole("button", { name: "Album", exact: true }).click();
  await expect(page.getByText("Not saved yet, retrying")).toBeVisible();
  mac.offline = false;
  await page.reload();
  await expect(page.getByRole("button", { name: "Photo P6.jpg, Album" })).toBeVisible();
  await expect.poll(() => mac.items.filter((m) => mac.vote(m.id) === "album").length).toBe(6);
});

test("photos with a guessed rotation are turned or confirmed together", async ({ page, mac }) => {
  for (const id of [1, 2, 3]) mac.change(id, { guessed: true, unsure: true });
  await page.goto("/trips/1");
  await page.getByRole("link", { name: "Rotation 3 to check" }).click();
  await expect(page.getByText("3 items", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Select", exact: true }).click();
  await tile(page, 1).click();
  await tile(page, 2).click();
  // Still here after turning, in case one turn isn't enough.
  await page.getByRole("button", { name: "Turn photos right" }).click();
  await page.getByRole("button", { name: "Turn photos right" }).click();
  await expect
    .poll(() => mac.sent("media/rotate"))
    .toEqual([
      { ids: [1, 2], turns: 1 },
      { ids: [1, 2], turns: 1 },
    ]);
  await expect(page.getByText("2 selected")).toBeVisible();
  await tile(page, 1).click();
  await tile(page, 2).click();
  await tile(page, 3).click();
  await page.getByRole("button", { name: "Confirm rotation" }).click();
  await expect(tile(page, 3)).toBeHidden();
  expect(mac.sent("media/rotate").at(-1)).toEqual({ ids: [3], turns: 0 });
  await expect(tile(page, 1)).toBeVisible();
  // Once they look right, they can go too.
  await tile(page, 1).click();
  await page.getByRole("button", { name: "Confirm rotation" }).click();
  await expect(tile(page, 1)).toBeHidden();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Nothing matches these filters" })).toBeVisible();
});

test("an open photo turns and takes number keys", async ({ page, mac }) => {
  mac.change(2, { file: `P2-${"long-name-".repeat(8)}.jpg` });
  await page.goto("/trips/1/grid?photo=2");
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("2 of 6")).toBeVisible();
  // A long name is cut short instead of pushing the buttons off the screen.
  const next = (await dialog.getByRole("button", { name: "Next" }).boundingBox())!;
  expect(next.x + next.width).toBeLessThanOrEqual(page.viewportSize()!.width);
  await dialog.getByRole("button", { name: "Turn photo right" }).click();
  await expect.poll(() => mac.items[1].v).toBe(2);
  await page.keyboard.press("4");
  await expect.poll(() => mac.vote(2)).toBe("album");
});

test("tabs show one choice, and each filter can be dropped", async ({ page, mac }) => {
  mac.change(2, { votes: { 1: "album" }, soft: true });
  mac.change(3, { votes: { 1: "album" } });
  await page.goto("/trips/1/grid?blurry=1&type=photo");
  const tabs = page.getByRole("group", { name: "Choice", exact: true });
  await expect(tabs.getByRole("button", { name: "All 1" })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Remove May be blurry" }).click();
  await tabs.getByRole("button", { name: "Album 2" }).click();
  await expect(page.getByText("2 items", { exact: true })).toBeVisible();
  expect(new URL(page.url()).search).toBe("?choice=album&type=photo");
  await tabs.getByRole("button", { name: "All 6" }).click();
  await expect(page.getByRole("main").getByText("6 items", { exact: true })).toBeVisible();
});

test("photos show whole in rows of one height, and the size and squares are remembered", async ({ page, mac }) => {
  mac.change(2, { w: 4000, h: 6000 });
  mac.change(3, { w: 9000, h: 3000 });
  await page.goto("/trips/1/grid");
  const box = async (id: number) => (await tile(page, id).boundingBox())!;
  const shape = async (id: number) => (await box(id)).width / (await box(id)).height;
  await expect(tile(page, 1)).toBeVisible();
  // As wide as each photo is, so nothing is cut off. Only a panorama gives some of its width.
  expect(await shape(1)).toBeCloseTo(1.5, 1);
  expect(await shape(2)).toBeCloseTo(2 / 3, 1);
  expect(await shape(3)).toBeCloseTo(2.4, 1);
  const [first, second] = [await box(1), await box(2)];
  if (Math.abs(first.y - second.y) < 2) expect(Math.abs(first.height - second.height)).toBeLessThan(1.5);
  const before = first.height;
  await page.getByRole("button", { name: "Filters" }).click();
  await page.getByRole("button", { name: "Larger photos" }).click();
  await page.getByRole("button", { name: "Squares" }).click();
  await page.keyboard.press("Escape");
  await expect.poll(() => shape(3)).toBeCloseTo(1, 1);
  await page.reload();
  await expect.poll(() => shape(3)).toBeCloseTo(1, 1);
  expect((await box(1)).height).toBeGreaterThan(before);
});

test("least sharp first puts every day together", async ({ page, mac }) => {
  mac.change(5, { sharp: 0.001, taken: "2026-05-02T10:00:05" });
  await page.goto("/trips/1/grid?order=soft");
  await expect(page.getByRole("heading", { name: "Least sharp first" })).toBeVisible();
  await expect(
    page
      .getByRole("listitem")
      .getByRole("button", { name: /^Photo/ })
      .first(),
  ).toHaveAccessibleName(/P5\.jpg/);
});

test("arrow keys move between photos", async ({ page, mac, isMobile }) => {
  test.skip(isMobile, "For keyboards");
  // Two rows of three, where the last of the first row is over the last two of the second.
  for (const id of [4, 5]) mac.change(id, { w: 4000, h: 6000 });
  await page.setViewportSize({ width: 600, height: 800 });
  await page.goto("/trips/1/grid");
  await expect(tile(page, 1)).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(tile(page, 1)).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(tile(page, 2)).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowDown");
  await expect(tile(page, 6)).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowDown");
  await expect(tile(page, 6)).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog").getByText("P6.jpg").last()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(tile(page, 6)).toBeFocused();
});

test("undo in an open photo goes back to the one that changed", async ({ page, mac }) => {
  mac.change(2, { votes: { 1: "share" } });
  await page.goto("/trips/1/grid?photo=2");
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("button", { name: "Undo" })).toBeDisabled();
  await dialog.getByRole("button", { name: "No", exact: true }).click();
  await expect.poll(() => mac.vote(2)).toBe("reject");
  await dialog.getByRole("button", { name: "Next" }).click();
  await expect(dialog.getByText("3 of 6")).toBeVisible();
  await dialog.getByRole("button", { name: "Undo" }).click();
  await expect(dialog.getByText("2 of 6")).toBeVisible();
  await expect.poll(() => mac.vote(2)).toBe("share");
});

test("going through the rotations to check takes one tap each", async ({ page, mac }) => {
  for (const id of [1, 2, 3]) mac.change(id, { guessed: true, unsure: true });
  await page.goto("/trips/1/grid?unsure=1");
  await tile(page, 1).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Confirm rotation" }).click();
  await expect(dialog.getByText("10:00, 2 of 3", { exact: true })).toBeVisible();
  // A turned one stays, so the result can be seen.
  await dialog.getByRole("button", { name: "Turn photo right" }).click();
  await expect(dialog.getByRole("button", { name: "Confirm rotation" })).toBeHidden();
  await expect(dialog.getByText("10:00, 2 of 3", { exact: true })).toBeVisible();
  expect(mac.sent("media/rotate")).toEqual([
    { ids: [1], turns: 0 },
    { ids: [2], turns: 1 },
  ]);
});

test("files that couldn't be opened can be found", async ({ page, mac }) => {
  mac.change(4, { error: "It's damaged, or it isn't really a photo." });
  await page.goto("/trips/1");
  await page.getByRole("link", { name: "See why" }).click();
  await expect(page.getByText("1 item", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: /P4\.jpg, couldn't be opened/ }).click();
  await expect(page.getByRole("dialog").getByText("It's damaged")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Remove Couldn't be opened" }).click();
  await expect(page.getByRole("group", { name: "Choice", exact: true }).getByRole("button", { name: "All 6" })).toBeVisible();
});

test("the counts are equally wide and fit the smallest phone, and what has none can't be pressed", async ({ page, mac }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  mac.items = Array.from({ length: 8888 }, (_, i) => mac.item(i + 1, { votes: i % 2 ? { 1: "album" } : i % 4 ? { 1: "maybe" } : {} }));
  await page.goto("/trips/1/grid?choice=album");
  const tabs = page.getByRole("group", { name: "Choice", exact: true }).getByRole("button");
  await expect(tabs).toHaveText(["All 8,888", "To sort 2,222", "Album 4,444", "Share 0", "Not sure 2,222", "No 0"]);
  const boxes = await tabs.evaluateAll((all) => all.map((t) => ({ ...t.getBoundingClientRect().toJSON(), said: Math.max(...[...t.children].map((c) => c.getBoundingClientRect().width)), ground: getComputedStyle(t).backgroundColor })));
  for (const { width, height, said } of boxes) {
    expect(Math.abs(width - boxes[0].width)).toBeLessThan(1);
    expect(Math.min(width, height)).toBeGreaterThanOrEqual(44);
    expect(said).toBeLessThanOrEqual(width);
  }
  // Only what shows now stands on something.
  expect(boxes.map(({ ground }) => ground !== "rgba(0, 0, 0, 0)")).toEqual([false, false, true, false, false, false]);
  for (const name of ["Share 0", "No 0"]) await expect(page.getByRole("button", { name, exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Album 4,444" })).toHaveAttribute("aria-pressed", "true");
});

test("on a phone every choice tab fits, and so does an open photo's position", async ({ page, mac }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  mac.items = Array.from({ length: 1234 }, (_, i) => mac.item(i + 1, { taken: `2026-05-01T10:00:00.${String(i).padStart(6, "0")}`, file: `P${i + 1}-${"long-name-".repeat(8)}.jpg` }));
  await page.goto("/trips/1/grid");
  const tabs = page.getByRole("group", { name: "Choice", exact: true }).getByRole("button");
  await expect(tabs).toHaveCount(6);
  for (const box of await tabs.evaluateAll((all) => all.map((t) => ({ right: t.getBoundingClientRect().right, cut: t.scrollWidth > t.clientWidth })))) {
    expect(box.right).toBeLessThanOrEqual(375);
    expect(box.cut).toBe(false);
  }
  await page.goto("/trips/1/grid?photo=1000");
  const place = page.getByRole("dialog").getByText("1,000 of 1,234");
  await expect(place).toBeVisible();
  expect(await place.evaluate((e) => e.scrollWidth <= e.clientWidth && e.getBoundingClientRect().right <= innerWidth)).toBe(true);
});

test("an open reject says what happens to its file", async ({ page, mac }) => {
  mac.change(2, { votes: { 1: "reject" }, state: "rejected" });
  await page.goto("/trips/1/grid?photo=2");
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Change your choice and finish again to bring it back.")).toBeVisible();
  await dialog.getByRole("button", { name: "Album", exact: true }).click();
  await expect(dialog.getByText("stays in the Rejects folder until you finish again")).toBeVisible();
});

test("what someone else would have chosen differently is one tap away", async ({ page, mac }) => {
  mac.change(1, { votes: { 1: "album", 2: "reject" } });
  mac.change(2, { votes: { 1: "album", 2: "album" } });
  await page.goto("/trips/1");
  await page.getByRole("link", { name: "We disagree, in the grid" }).click();
  await expect(page.getByText("1 item", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Photo P1.jpg, Album, Alex: No" })).toBeVisible();
});

test("a large trip only draws what's near the screen, in the same places", async ({ page, mac, isMobile }) => {
  // Two days, and shapes that make rows of all kinds.
  const shapes = [[6000, 4000], [4000, 6000], [4000, 3000], [9000, 3000], [3000, 4000]];
  mac.items = Array.from({ length: 1500 }, (_, i) => mac.item(i + 1, { w: shapes[i % 5][0], h: shapes[i % 5][1], taken: `2026-05-0${i < 700 ? 1 : 2}T10:00:00.${String(i).padStart(6, "0")}` }));
  await page.goto("/trips/1/grid");
  await expect(tile(page, 1)).toBeVisible();
  await expect(page.getByText("1,500 items")).toBeAttached();
  const drawn = () => page.locator("li[data-id]").count();
  expect(await drawn()).toBeLessThan(400);
  // What a piece has inside ends exactly where the piece does, or photos would jump while scrolling.
  const off = () =>
    page.evaluate(() =>
      Math.max(...[...document.querySelectorAll("ul:has(> li[data-id])")].map((ul) => Math.abs(ul.getBoundingClientRect().bottom - Math.max(...[...ul.children].map((li) => li.getBoundingClientRect().bottom))))),
    );
  expect(await off()).toBeLessThan(0.5);
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await expect(tile(page, 1500)).toBeInViewport();
  expect(await off()).toBeLessThan(0.5);
  expect(await drawn()).toBeLessThan(400);

  // Closing one far from here lands on it.
  await page.goto("/trips/1/grid?photo=690");
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await expect(tile(page, 690)).toBeFocused();
  await expect(tile(page, 690)).toBeInViewport();
  if (isMobile) return;
  // The keys go on from there, also after scrolling away and over the end of the day.
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect(tile(page, 1)).toBeInViewport();
  for (let i = 0; i < 12; i++) await page.keyboard.press("ArrowRight");
  await expect(tile(page, 702)).toBeFocused();
  await expect(tile(page, 702)).toBeInViewport();
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowUp");
  const at = await page.evaluate(() => Number(document.activeElement!.closest("li")!.dataset.id));
  expect(at).toBeLessThan(700);
  expect(at).toBeGreaterThan(660);
});
