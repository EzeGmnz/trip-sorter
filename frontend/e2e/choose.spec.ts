import { expect, test } from "./mac";

test("duplicates: keep the best, reject the rest", async ({ page, mac }) => {
  for (const id of [1, 2, 3]) mac.change(id, { group: 5, sharp: id === 2 ? 0.9 : 0.1 });
  for (const id of [4, 5]) mac.change(id, { group: 6 });
  mac.groups = { 5: false, 6: false };
  await page.goto("/trips/1");
  await page.getByRole("link", { name: /Duplicates/ }).click();
  await expect(page.getByText("1 of 2")).toBeVisible();
  await expect(page.getByRole("button", { name: "Choose what to keep" })).toBeDisabled();
  await page.keyboard.press("2");
  await expect(page.getByText("Sharpest")).toBeVisible();
  await page.getByRole("button", { name: "Keep 1, reject 2" }).click();
  await expect(page.getByText("2 of 2")).toBeVisible();
  expect(mac.sent("trips/1/groups/5")).toEqual([{ keep: [2], choice: "album" }]);

  await page.keyboard.press("1");
  await page.keyboard.press("2");
  await expect(page.getByRole("button", { name: "Keep all 2" })).toBeVisible();
  await page.keyboard.press("1");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Nothing left to choose")).toBeVisible();
  expect(mac.sent("trips/1/groups/6")).toEqual([{ keep: [5], choice: "album" }]);
  await page.getByRole("button", { name: "All", exact: true }).click();
  await expect(page.getByText("1 of 2")).toBeVisible();
  await expect(page.getByRole("button", { name: "Keep 1, reject 2" })).toBeEnabled();
});

test("duplicates: the link from a photo opens its set, and zoom is shared", async ({ page, mac, isMobile }) => {
  for (const id of [1, 2]) mac.change(id, { group: 5 });
  for (const id of [3, 4, 5]) mac.change(id, { group: 6 });
  mac.groups = { 5: false, 6: false };
  mac.change(1, { votes: { 1: "album" } });
  mac.change(2, { votes: { 1: "album" } });
  await page.goto("/trips/1/sort");
  await page.getByRole("link", { name: "3 similar" }).click();
  await expect(page.getByRole("button", { name: "Back to sorting" })).toBeVisible();
  await page.keyboard.press("Space");
  await expect(page.getByTestId("zoomed")).toHaveCount(isMobile ? 1 : 3);
  if (isMobile) return;

  // A trackpad pinch over one of them zooms them all, and dragging moves them all.
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("zoomed")).toHaveCount(0);
  await page.getByAltText("P4.jpg").first().hover();
  await page.keyboard.down("Control");
  await page.mouse.wheel(0, -120);
  await page.keyboard.up("Control");
  const photos = page.getByTestId("zoomed").locator("img:first-child");
  await expect(photos).toHaveCount(3);
  const left = async () => Promise.all([0, 1, 2].map(async (i) => Math.round((await photos.nth(i).boundingBox())!.x)));
  const before = await left();
  const box = (await page.getByTestId("zoomed").nth(1).boundingBox())!;
  await page.mouse.move(box.x + 100, box.y + 100);
  await page.mouse.down();
  await page.mouse.move(box.x + 60, box.y + 100, { steps: 4 });
  await page.mouse.up();
  const after = await left();
  expect(after.map((x, i) => x - before[i])).toEqual([-40, -40, -40]);
  expect(mac.requests).toEqual([]);
});

test("compare: winners, an odd one out and undo", async ({ page, mac }) => {
  for (const id of [1, 2, 3]) mac.change(id, { votes: { 1: "maybe" } });
  await page.goto("/trips/1/compare");
  await expect(page.getByText("1 of 2")).toBeVisible();
  await page.getByRole("button", { name: "Pick this one" }).nth(1).click();
  await expect(page.getByText("One left on its own")).toBeVisible();
  await expect.poll(() => [mac.vote(1), mac.vote(2)]).toEqual(["reject", "album"]);
  await page.keyboard.press("z");
  await expect(page.getByText("1 of 2")).toBeVisible();
  await expect.poll(() => [mac.vote(1), mac.vote(2)]).toEqual(["maybe", "maybe"]);
  await page.getByRole("button", { name: "Keep both" }).click();
  await page.getByRole("button", { name: "Skip" }).click();
  await expect(page.getByText("That was the last pair")).toBeVisible();
  await expect.poll(() => [1, 2, 3].map((id) => mac.vote(id))).toEqual(["album", "album", "maybe"]);
});

test("duplicates: a set can be undone, from the keyboard or at the end", async ({ page, mac }) => {
  for (const id of [1, 2]) mac.change(id, { group: 5 });
  for (const id of [3, 4]) mac.change(id, { group: 6 });
  mac.change(2, { votes: { 1: "maybe" } });
  mac.groups = { 5: false, 6: false };
  await page.goto("/trips/1/duplicates");
  await expect(page.getByRole("button", { name: "Undo the last set" })).toBeDisabled();
  await page.keyboard.press("1");
  await page.keyboard.press("Enter");
  await expect(page.getByText("2 of 2")).toBeVisible();
  await page.keyboard.press("z");
  await expect(page.getByText("1 of 2")).toBeVisible();
  await expect.poll(() => [mac.vote(1), mac.vote(2), mac.groups[5]]).toEqual([null, "maybe", false]);
  // What was ticked is still ticked.
  await page.keyboard.press("Enter");
  await expect(page.getByText("2 of 2")).toBeVisible();
  await page.getByRole("button", { name: "Reject all" }).click();
  await expect(page.getByText("Nothing left to choose")).toBeVisible();
  await page.getByRole("button", { name: "Undo the last set" }).click();
  await expect(page.getByText("2 of 2")).toBeVisible();
  await expect.poll(() => [mac.vote(3), mac.vote(4)]).toEqual([null, null]);
});

test("duplicates: keeps its place when more photos are added", async ({ page, mac }) => {
  for (const id of [1, 2]) mac.change(id, { group: 5 });
  for (const id of [3, 4]) mac.change(id, { group: 6 });
  mac.groups = { 5: false, 6: false };
  await page.goto("/trips/1/duplicates");
  await page.getByRole("button", { name: "Skip this set" }).click();
  await expect(page.getByText("2 of 2")).toBeVisible();
  // The set on screen gained a photo, so the Mac made it again.
  for (const id of [3, 4, 5]) mac.change(id, { group: 9 });
  mac.groups = { 5: false, 9: false };
  await page.waitForTimeout(2100);
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.getByRole("button", { name: /P5\.jpg/ }).or(page.getByRole("button", { name: "Show shot 3" })).first()).toBeVisible();
  await expect(page.getByText("2 of 2")).toBeVisible();
});

test("photos can be turned while choosing between them", async ({ page, mac, isMobile }) => {
  for (const id of [1, 2]) mac.change(id, { group: 5, votes: { 1: "maybe" } });
  mac.groups = { 5: false };
  await page.goto("/trips/1/duplicates");
  await page.getByRole("button", { name: "Turn P1.jpg right" }).click();
  await expect.poll(() => mac.items[0].v).toBe(2);
  if (!isMobile) await page.getByAltText("P2.jpg").hover();
  await page.keyboard.press("r");
  await expect.poll(() => mac.sent("media/rotate").length).toBe(2);
  expect(mac.sent("media/rotate")[1]).toEqual({ ids: [isMobile ? 1 : 2], turns: 1 });
  expect(mac.sent("trips/1/groups/5")).toEqual([]);
  await page.goto("/trips/1/compare");
  await page.getByRole("button", { name: "Turn P2.jpg right" }).click();
  await expect.poll(() => mac.sent("media/rotate").at(-1)).toEqual({ ids: [2], turns: 1 });
  await expect(page.getByText("1 of 1")).toBeVisible();
});

test("compare: a skipped pair stays as it was, and nothing is off the screen in landscape", async ({ page, mac }) => {
  await page.setViewportSize({ width: 734, height: 343 });
  for (const id of [1, 2, 3, 4]) mac.change(id, { votes: { 1: "maybe" } });
  await page.goto("/trips/1/compare");
  await expect(page.getByText("The other is a No.")).toBeVisible();
  for (const name of ["Keep both", "Neither", "Skip", "Undo"]) await expect(page.getByRole("button", { name })).toBeInViewport({ ratio: 1 });
  for (const n of [0, 1]) await expect(page.getByRole("button", { name: "Pick this one" }).nth(n)).toBeInViewport({ ratio: 1 });
  await page.getByRole("button", { name: "Skip" }).click();
  await expect(page.getByText("2 of 2")).toBeVisible();
  await page.keyboard.press("z");
  await expect(page.getByText("1 of 2")).toBeVisible();
  expect(mac.requests).toEqual([]);
});
