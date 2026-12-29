import { card, expect, test } from "./mac";

test("saves the photo on screen, and says when the original is missing", async ({ page, mac, isMobile }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  mac.change(2, { kind: "video", seconds: 5 });
  mac.missing.add(3);
  await page.goto("/trips/1/sort");
  const button = page.getByRole("button", { name: "Download photo" });
  if (isMobile) {
    await button.click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText("Press and hold the photo, then tap Save to Photos.")).toBeVisible();
    const photo = dialog.getByRole("img", { name: "P1.jpg" });
    await expect(photo).toHaveAttribute("src", "/files/1/download?v=1&show=1");
    // Reachable by a finger, with the phone's own menu.
    const box = (await photo.boundingBox())!;
    expect(await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.tagName, [box.x + box.width / 2, box.y + box.height / 2])).toBe("IMG");
    await dialog.getByRole("button", { name: "Close" }).click();
  } else {
    const started = page.waitForEvent("download");
    await button.click();
    expect((await started).url()).toContain("/files/1/download?v=1");
  }
  await page.keyboard.press("ArrowRight");
  await expect(card(page)).toHaveAttribute("data-id", "2");
  await expect(button).toBeHidden();
  await page.keyboard.press("ArrowRight");
  await button.click();
  await expect(page.getByRole("alert").filter({ hasText: "The original isn't available on the Mac." })).toBeVisible();
  await expect(card(page)).toHaveAttribute("data-id", "3");
});

test("shows that the first full-size photo takes a moment, also from the grid", async ({ page }) => {
  let ready = () => {};
  const held = new Promise<void>((resolve) => (ready = resolve));
  await page.goto("/trips/1/grid?photo=2");
  await page.route("**/api/media/2/prepare", async (route) => {
    await held;
    await route.fallback();
  });
  await page.getByRole("dialog").getByRole("button", { name: "Download photo" }).click();
  await expect(page.getByRole("button", { name: "Getting the full-size photo" })).toBeDisabled();
  ready();
  await expect(page.getByRole("button", { name: "Getting the full-size photo" })).toBeHidden();
});
