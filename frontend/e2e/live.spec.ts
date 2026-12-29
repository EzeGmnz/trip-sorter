import { card, expect, test } from "./mac";

test("a Live Photo can stand for any of its frames, and go back", async ({ page, mac }) => {
  mac.change(1, { live: true });
  await page.goto("/trips/1/sort");
  await page.getByRole("button", { name: "Choose frame" }).click();
  const dialog = page.getByRole("dialog");
  // The other one is only for screen readers.
  const shown = dialog.getByRole("status").first();
  await expect(shown).toHaveText("Main photo 4032 × 3024");
  const use = dialog.getByRole("button", { name: /^Use/ });
  await expect(use).toBeDisabled();

  const strip = dialog.getByRole("slider", { name: "Frame" });
  const box = (await strip.boundingBox())!;
  expect(box.x + box.width).toBeLessThanOrEqual(page.viewportSize()!.width);
  await expect(use).toBeInViewport({ ratio: 1 });
  await page.mouse.move(box.x + 4, box.y + 20);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.35, box.y + 20, { steps: 5 });
  await page.mouse.up();
  await expect(shown).toHaveText("Frame 11 of 30 1440 × 1080");
  // Arrow keys move along the frames instead of choosing behind the dialog.
  await page.keyboard.press("ArrowRight");
  await expect(dialog.getByRole("img", { name: "Frame 12" })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(dialog).toBeHidden();
  expect(mac.requests).toEqual([{ path: "media/1/frame", body: { seconds: 1.1 } }]);
  await expect(card(page)).toHaveAttribute("data-id", "1");
  await expect(card(page).locator("img").first()).toHaveAttribute("src", /v=2/);

  await page.getByRole("button", { name: "Choose frame" }).click();
  await expect(shown).toHaveText(/Frame 12/);
  await dialog.getByRole("button", { name: "Main photo", exact: true }).click();
  await dialog.getByRole("button", { name: "Use main photo" }).click();
  await expect(dialog).toBeHidden();
  expect(mac.requests.at(-1)?.body).toEqual({ seconds: null });
});

test("a frame can be picked from an open photo, and closing changes nothing", async ({ page, mac }) => {
  mac.change(2, { live: true });
  await page.goto("/trips/1/grid?photo=2");
  await page.getByRole("button", { name: "Choose frame" }).click();
  await expect(page.getByRole("button", { name: "Use main photo" })).toBeVisible();
  await page.keyboard.press("ArrowLeft");
  await expect(page.getByRole("button", { name: "Use this frame" })).toBeEnabled();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog").getByText("2 of 6")).toBeVisible();
  expect(mac.requests).toEqual([]);
  // Only Live Photos have frames.
  await page.getByRole("button", { name: "Next" }).click();
  await expect(page.getByText("3 of 6")).toBeVisible();
  await expect(page.getByRole("button", { name: "Choose frame" })).toBeHidden();
});

test("only the owner picks frames, because they decide what's made", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  mac.change(1, { live: true });
  await page.goto("/trips/1/sort");
  await expect(card(page)).toBeVisible();
  await expect(page.getByRole("button", { name: "Choose frame" })).toBeHidden();
});
