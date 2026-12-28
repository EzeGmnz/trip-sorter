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
  await page.getByRole("button", { name: "Still not sure" }).click();
  await expect(page.getByText("That was the last pair")).toBeVisible();
  await expect.poll(() => [1, 2, 3].map((id) => mac.vote(id))).toEqual(["album", "album", "maybe"]);
});
