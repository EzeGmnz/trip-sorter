import { card, expect, test } from "./mac";

test.use({ viewport: { width: 390, height: 844 } });

test("a tall photo fills the screen or shows whole, and this device remembers", async ({ page, mac }) => {
  mac.change(1, { w: 4000, h: 6000 });
  await page.goto("/trips/1/sort");
  const photo = card(page).getByRole("img");
  const box = async () => (await photo.boundingBox())!;
  await expect.poll(async () => (await box()).height).toBe(844);
  await page.getByRole("button", { name: "Show the whole photo" }).click();
  // All of it, clear of what's above and of the choices.
  await expect.poll(async () => (await box()).y).toBeGreaterThanOrEqual(60);
  const [whole, choices] = [await box(), (await page.getByRole("button", { name: "Album", exact: true }).boundingBox())!];
  expect(whole.y + whole.height).toBeLessThanOrEqual(choices.y);
  expect(whole.x).toBeGreaterThanOrEqual(0);
  await page.reload();
  await page.getByRole("button", { name: "Fill the screen" }).click();
  await expect.poll(async () => (await box()).height).toBe(844);
});

test("a wide photo always shows whole", async ({ page }) => {
  await page.goto("/trips/1/sort");
  await expect(card(page)).toBeVisible();
  await expect(page.getByRole("button", { name: /Fill the screen|Show the whole photo/ })).toBeHidden();
  await expect.poll(async () => (await card(page).getByRole("img").boundingBox())!.y).toBeGreaterThanOrEqual(60);
});
