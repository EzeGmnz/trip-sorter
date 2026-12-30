import type { Locator, Page } from "@playwright/test";
import { expect, test } from "./mac";

const stage = (page: Page) => page.getByRole("dialog", { name: "Edit photo" });
const set = (slider: Locator, value: number) => slider.fill(String(value));
/** What a picture is drawn through, as the 256 numbers of its filter. */
const table = (picture: Locator) =>
  picture.evaluate((e) => {
    for (let at: Element | null = e; at; at = at.parentElement) {
      const id = /url\("?#(.+?)"?\)/.exec(getComputedStyle(at).filter)?.[1];
      if (id) return document.getElementById(id)!.querySelector("feFuncR")!.getAttribute("tableValues")!.split(" ").map(Number);
    }
    return null;
  });

test("a photo gets brighter, everywhere it shows, and goes back", async ({ page, mac }) => {
  const { file } = mac.items.find((m) => m.id === 2)!;
  await page.goto("/trips/1/grid?photo=2");
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  const photo = stage(page).getByRole("img", { name: /IMG|DSC|\./ }).first();
  await expect(photo).toBeVisible();
  await expect(stage(page).getByRole("button", { name: "Save" })).toBeDisabled();
  expect(await table(photo)).toBeNull();
  await set(page.getByRole("slider", { name: "Brightness" }), 40);
  await set(page.getByRole("slider", { name: "Contrast" }), -10);
  await page.getByRole("radio", { name: "Open shadows" }).click();
  expect((await table(photo))![64]).toBeGreaterThan(0.35);

  // Held, it shows without.
  const hold = page.getByRole("button", { name: /^Hold to see/ });
  await hold.focus();
  await page.keyboard.down(" ");
  expect(await table(photo)).toBeNull();
  await page.keyboard.up(" ");
  expect(await table(photo)).not.toBeNull();
  // Or until it's pressed again, for who doesn't know about holding it.
  const before = stage(page).getByRole("button", { name: "Before" });
  await before.click();
  expect(await table(photo)).toBeNull();
  await before.click();
  expect(await table(photo)).not.toBeNull();
  // The controls stay on screen, whatever its size.
  await expect(stage(page).getByRole("button", { name: "Save" })).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect(mac.requests).toEqual([]);

  await stage(page).getByRole("button", { name: "Save" }).click();
  await expect(stage(page)).toBeHidden();
  expect(mac.requests).toEqual([{ path: "trips/1/adjust", body: { ids: [2], tone: { brightness: 40, contrast: -10, curve: "shadows" } } }]);
  // The open photo and its tile in the grid are as bright as its copies will be.
  for (const shown of [page.getByTestId("slides").getByRole("img", { name: file }), page.locator("li[data-id='2'] img").last()]) await expect.poll(async () => (await table(shown))?.[64] ?? 0).toBeGreaterThan(0.35);
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await expect(page.getByRole("slider", { name: "Brightness" })).toHaveValue("40");
  await stage(page).getByRole("button", { name: "As it was taken" }).click();
  await stage(page).getByRole("button", { name: "Save" }).click();
  await expect.poll(() => mac.requests.at(-1)?.body).toEqual({ ids: [2], tone: null });
});

test("a photo is cropped and straightened, and comes back whole", async ({ page, mac }) => {
  await page.goto("/trips/1/grid?photo=2");
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await page.getByRole("button", { name: "Crop" }).click();
  const frame = page.getByTestId("frame");
  const whole = (await frame.boundingBox())!;

  // Its corners can be reached, and a drag inside moves it.
  const corner = page.getByRole("button", { name: /^Bottom right/ });
  const at = (await corner.boundingBox())!;
  expect(Math.min(at.width, at.height)).toBeGreaterThanOrEqual(44);
  await page.mouse.move(at.x + at.width / 2, at.y + at.height / 2);
  await page.mouse.down();
  await page.mouse.move(at.x + at.width / 2 - whole.width / 2, at.y + at.height / 2 - whole.height / 2, { steps: 4 });
  await page.mouse.up();
  const half = (await frame.boundingBox())!;
  expect(half.width).toBeCloseTo(whole.width / 2, -1);
  await page.mouse.move(half.x + half.width / 2, half.y + half.height / 2);
  await page.mouse.down();
  await page.mouse.move(half.x + half.width / 2 + 30, half.y + half.height / 2 + 20, { steps: 4 });
  await page.mouse.up();
  const moved = (await frame.boundingBox())!;
  expect([moved.x - half.x, moved.y - half.y].map(Math.round)).toEqual([30, 20]);

  // One press at a time is a tenth of a degree. A steep turn makes the frame smaller, and going back gives that back.
  await page.getByRole("button", { name: "Show all of it" }).click();
  await page.getByRole("button", { name: "A little to the right" }).click();
  await expect(page.getByText("+0.1°")).toBeVisible();
  await set(page.getByRole("slider", { name: "Straighten" }), 10);
  expect((await frame.boundingBox())!.width).toBeLessThan(whole.width * 0.95);
  await set(page.getByRole("slider", { name: "Straighten" }), 0);
  expect((await frame.boundingBox())!.width).toBeCloseTo(whole.width, 0);

  // A tall crop leaves the controls where they are.
  await page.getByRole("radio", { name: "9:16" }).click();
  await page.getByRole("button", { name: "Light" }).click();
  await expect(page.getByRole("button", { name: "Save" })).toBeInViewport({ ratio: 1 });
  await page.getByRole("button", { name: "Crop" }).click();
  expect((await page.getByRole("slider", { name: "Straighten" }).boundingBox())!.width).toBeGreaterThan(140);
  await page.getByRole("radio", { name: "1:1" }).click();
  const square = (await frame.boundingBox())!;
  expect(square.width).toBeCloseTo(square.height, 0);
  await frame.focus();
  await page.keyboard.press("ArrowRight");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(stage(page)).toBeHidden();
  const { trim, ...rest } = mac.requests.at(-1)!.body as { trim: { angle: number; box: number[] } };
  expect(rest).toEqual({ ids: [2] });
  expect(trim.angle).toBe(0);
  const item = mac.items.find((m) => m.id === 2)!;
  expect(item.w / item.h).toBeCloseTo(1, 1);

  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await page.getByRole("button", { name: "Crop" }).click();
  await page.getByRole("button", { name: "Show all of it" }).click();
  await page.getByRole("button", { name: "Save" }).click();
  await expect.poll(() => mac.requests.at(-1)?.body).toEqual({ ids: [2], trim: null });
});

test("several photos get the same light, but no crop", async ({ page, mac }) => {
  await page.goto("/trips/1/grid");
  await page.getByRole("button", { name: "Select", exact: true }).click();
  const photos = page.locator("li[data-id]");
  await photos.nth(0).click();
  await photos.nth(1).click();
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await expect(page.getByText("For 2 photos")).toBeVisible();
  await expect(page.getByRole("button", { name: "Crop" })).toHaveCount(0);
  await page.getByRole("radio", { name: "Faded" }).click();
  await page.getByRole("button", { name: "Save" }).click();
  await expect.poll(() => (mac.requests.at(-1)?.body as { tone: object }).tone).toEqual({ brightness: 0, contrast: 0, curve: "faded" });
  expect((mac.requests.at(-1)!.body as { ids: number[] }).ids).toHaveLength(2);
});

test("a copy opens in Lightroom, and Finder shows the original", async ({ page, mac }) => {
  await page.goto("/trips/1/grid?photo=2");
  await page.getByRole("button", { name: "Open in", exact: true }).click();
  await expect(page.getByText("the original never changes")).toBeVisible();
  await page.getByRole("button", { name: "Lightroom" }).click();
  await expect(page.getByText(/is opening in Lightroom on your Mac/)).toBeVisible();
  await page.getByRole("button", { name: "Open in", exact: true }).click();
  await page.getByRole("button", { name: "Show in Finder" }).click();
  await expect(page.getByText(/^Finder shows/)).toBeVisible();
  expect(mac.requests).toEqual([
    { path: "media/2/open", body: { app: "lightroom" } },
    { path: "media/2/open", body: { app: "files" } },
  ]);
});

test("only the owner edits", async ({ page, mac }) => {
  mac.me = mac.people[1];
  await page.goto("/trips/1/grid?photo=2");
  await expect(page.getByRole("button", { name: "Next" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Edit", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Open in", exact: true })).toHaveCount(0);
});
