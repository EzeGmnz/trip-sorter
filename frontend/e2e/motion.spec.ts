import type { Page } from "@playwright/test";
import { card, expect, test, touches } from "./mac";

const shows = (page: Page, id: number) => expect(card(page)).toHaveAttribute("data-id", String(id));
const offset = (page: Page) => card(page).evaluate((e) => new DOMMatrix(getComputedStyle(e).transform).e);

test("a drag moves only the photo, without drawing the page again", async ({ page }) => {
  await page.goto("/trips/1/sort");
  await shows(page, 1);
  await page.waitForTimeout(500);
  const box = (await card(page).boundingBox())!;
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 20, y);
  await page.evaluate(() => {
    const seen: string[] = ((window as unknown as { seen: string[] }).seen = []);
    new MutationObserver((all) => all.forEach((m) => seen.push(`${m.type} ${m.attributeName}`))).observe(document.body, { subtree: true, childList: true, attributes: true, characterData: true });
  });
  await page.mouse.move(x + 50, y, { steps: 10 });
  await page.waitForTimeout(100);
  expect(await offset(page)).toBe(50);
  expect(new Set(await page.evaluate(() => (window as unknown as { seen: string[] }).seen))).toEqual(new Set(["attributes style"]));
  await page.mouse.up();
  await expect(card(page)).toHaveCSS("transform", "none");
  await shows(page, 1);
});

test("the next photo takes a swipe while the last one is still leaving", async ({ page, mac }) => {
  await page.goto("/trips/1/sort");
  await shows(page, 1);
  const touch = await touches(page);
  const box = (await card(page).boundingBox())!;
  const [x, y] = [Math.round(box.x + box.width / 2), Math.round(box.y + box.height / 2)];
  for (let i = 0; i < 4; i++) {
    await touch("touchStart", [[x, y]]);
    for (const dx of [30, 70, 120]) await touch("touchMove", [[x + dx, y]]);
    await touch("touchEnd", []);
  }
  await shows(page, 5);
  await expect.poll(() => [1, 2, 3, 4].map((id) => mac.vote(id))).toEqual(["album", "album", "album", "album"]);
});

test("undo brings a photo back from the side it left by", async ({ page }) => {
  await page.goto("/trips/1/sort");
  await shows(page, 1);
  await page.keyboard.press("ArrowLeft");
  await shows(page, 2);
  await page.waitForTimeout(500);
  const from = page.evaluate(
    () =>
      new Promise<number>((resolve) => {
        const look = () => {
          const e = document.querySelector("[data-testid=card][data-id='1']");
          if (e) resolve(new DOMMatrix(getComputedStyle(e).transform).e);
          else requestAnimationFrame(look);
        };
        look();
      }),
  );
  await page.keyboard.press("z");
  expect(await from).toBeLessThan(0);
  await expect(card(page)).toHaveCSS("transform", "none");
  await shows(page, 1);
});

test("with reduced motion, photos change places without moving", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/trips/1/sort");
  await shows(page, 1);
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("z");
  await shows(page, 1);
  // In the first frame that's drawn. An animation would take many.
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  expect(await offset(page)).toBe(0);
  await page.getByRole("button", { name: "Filters" }).click();
  const sheet = page.getByRole("region", { name: "Filters" });
  await expect(sheet).toBeInViewport({ ratio: 0.9 });
});

test("on a phone the filters are pulled down to close", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 780 });
  await page.goto("/trips/1/sort");
  await page.getByRole("button", { name: "Filters" }).click();
  const sheet = page.getByRole("region", { name: "Filters" });
  await expect(sheet).toBeInViewport({ ratio: 1 });
  const title = (await sheet.getByRole("heading", { name: "Filters" }).boundingBox())!;
  await page.mouse.move(title.x + 60, title.y + 10);
  await page.mouse.down();
  await page.mouse.move(title.x + 60, title.y + 160, { steps: 8 });
  await page.mouse.up();
  await expect(sheet).toBeHidden();
  await shows(page, 1);
});

test.describe("an open photo from the grid", () => {
  const track = (page: Page) => page.getByTestId("slides");
  const at = (page: Page) => track(page).evaluate((e) => new DOMMatrix(getComputedStyle(e).transform).e);
  /** Where the photos are in each frame after something was pressed, until they rest. */
  const slide = async (page: Page, press: () => Promise<void>) => {
    await track(page).evaluate((e) => {
      const seen: number[] = ((window as unknown as { seen: number[] }).seen = []);
      const look = () => {
        seen.push(new DOMMatrix(getComputedStyle(e).transform).e);
        if (seen.length < 600) requestAnimationFrame(look);
      };
      look();
    });
    await press();
    await expect.poll(() => page.evaluate(() => (window as unknown as { seen: number[] }).seen.some((x) => x))).toBe(true);
    await expect(track(page)).toHaveCSS("transform", "none");
    return page.evaluate(() => (window as unknown as { seen: number[] }).seen.filter((x) => x));
  };

  test("the next one slides in from the right, and the one before from the left", async ({ page }) => {
    await page.goto("/trips/1/grid?photo=2");
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText("10:00, 2 of 6", { exact: true })).toBeVisible();
    const next = await slide(page, () => dialog.getByRole("button", { name: "Next" }).click());
    await expect(dialog.getByText("10:00, 3 of 6", { exact: true })).toBeVisible();
    expect(next[0]).toBeGreaterThan(100);
    expect(Math.min(...next)).toBeGreaterThan(-20);
    const back = await slide(page, () => dialog.getByRole("button", { name: "Previous" }).click());
    await expect(dialog.getByText("10:00, 2 of 6", { exact: true })).toBeVisible();
    expect(back[0]).toBeLessThan(-100);
    // Whoever can't see them hears of one photo only.
    await expect(dialog.getByRole("img")).toHaveCount(1);
  });

  test("they follow a finger, and go back when it changes its mind", async ({ page }) => {
    await page.goto("/trips/1/grid?photo=1");
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText("10:00, 1 of 6", { exact: true })).toBeVisible();
    const box = (await track(page).boundingBox())!;
    const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
    const drag = async (by: number, shown = by, then = 0) => {
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(x + by, y, { steps: 6 });
      await expect.poll(() => at(page)).toBe(shown);
      if (then) await page.mouse.move(x + then, y, { steps: 6 });
      // Resting before it lifts, so this isn't a flick.
      await page.waitForTimeout(150);
      await page.mouse.up();
      await expect(track(page)).toHaveCSS("transform", "none");
    };
    await drag(-150, -150, -10);
    await expect(dialog.getByText("10:00, 1 of 6", { exact: true })).toBeVisible();
    // There's nothing before the first one.
    await drag(150, 50);
    await expect(dialog.getByText("10:00, 1 of 6", { exact: true })).toBeVisible();
    await drag(-150);
    await expect(dialog.getByText("10:00, 2 of 6", { exact: true })).toBeVisible();
    await drag(150);
    await expect(dialog.getByText("10:00, 1 of 6", { exact: true })).toBeVisible();
  });

  test("pressing quickly never waits, and ends on the right one", async ({ page }) => {
    await page.goto("/trips/1/grid?photo=1");
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText("10:00, 1 of 6", { exact: true })).toBeVisible();
    for (let i = 0; i < 4; i++) await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowLeft");
    await expect(dialog.getByText("10:00, 4 of 6", { exact: true })).toBeVisible();
    await expect(track(page)).toHaveCSS("transform", "none");
    await expect(dialog.getByRole("img")).toHaveAttribute("src", /\/4\//);
  });

  test("with reduced motion they change places at once", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/trips/1/grid?photo=1");
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: "Next" }).click();
    await expect(dialog.getByText("10:00, 2 of 6", { exact: true })).toBeVisible();
    expect(await at(page)).toBe(0);
  });
});
