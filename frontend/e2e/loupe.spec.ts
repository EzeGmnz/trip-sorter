import { expect, test } from "./mac";

test.use({ loupe: true });

test.beforeEach(({ mac }) => {
  for (const id of [2, 3, 4]) mac.change(id, { group: 1 });
  mac.groups = { 1: false };
});

test("moving the loupe moves it in every shot, and the ones pressed stay", async ({ page, mac }) => {
  const spots = new Set<string>();
  page.on("request", (r) => r.url().includes("spot-") && spots.add(new URL(r.url()).pathname));
  await page.goto("/trips/1/duplicates");
  const lens = page.getByTestId("lens");
  // It starts on the subject.
  await expect.poll(() => [...spots].sort()).toEqual([2, 3, 4].map((id) => `/files/${id}/spot-450-450`));
  const before = (await lens.boundingBox())!;
  const large = (await page.getByTestId("loupe").locator("[data-shot]").boundingBox())!;
  await page.mouse.move(before.x + before.width / 2, before.y + before.height / 2);
  await page.mouse.down();
  await page.mouse.move(large.x + large.width * 0.7, before.y + before.height / 2, { steps: 5 });
  await page.mouse.up();
  expect((await lens.boundingBox())!.x).toBeGreaterThan(before.x + 20);
  await expect.poll(() => spots.size).toBe(6);

  await page.getByRole("button", { name: "Keep P3.jpg" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Shot 2 of 3" })).toBeVisible();
  await page.getByRole("button", { name: /Keep 1, reject 2/ }).click();
  await expect.poll(() => [2, 3, 4].map((id) => mac.vote(id))).toEqual(["reject", "album", "reject"]);
});

test("the next set is made ready while this one is looked at", async ({ page, mac }) => {
  for (const id of [5, 6]) mac.change(id, { group: 2 });
  mac.groups = { 1: false, 2: false };
  const asked = Promise.all([5, 6].map((id) => page.waitForRequest((r) => r.url().includes(`/files/${id}/spot-450-450?`))));
  await page.goto("/trips/1/duplicates");
  await asked;
  await expect(page.getByText("1 of 2")).toBeVisible();
});

test("the loupe moves with the keyboard, and stops at the edge", async ({ page }) => {
  await page.goto("/trips/1/duplicates");
  const lens = page.getByTestId("lens");
  await lens.focus();
  const before = (await lens.boundingBox())!;
  await page.keyboard.press("ArrowRight");
  await expect.poll(async () => (await lens.boundingBox())!.x).toBeGreaterThan(before.x + 3);
  await expect(page.getByRole("status").filter({ hasText: "Shot 1 of 3" })).toBeVisible();
  for (let i = 0; i < 60; i++) await page.keyboard.press("ArrowLeft");
  const large = (await page.getByTestId("loupe").locator("[data-shot]").boundingBox())!;
  const box = (await lens.boundingBox())!;
  expect(box.x + box.width / 2).toBeGreaterThan(large.x);
});

test("shots can be compared next to each other instead, and this device remembers", async ({ page }) => {
  await page.goto("/trips/1/duplicates");
  await expect(page.getByTestId("loupe")).toBeVisible();
  await page.getByRole("button", { name: "Compare next to each other" }).click();
  await expect(page.getByTestId("loupe")).toBeHidden();
  await page.reload();
  await expect(page.getByRole("button", { name: "Compare with the loupe" })).toBeVisible();
  await expect(page.getByTestId("loupe")).toBeHidden();
});
