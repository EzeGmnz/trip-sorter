import type { Page } from "@playwright/test";
import { card, expect, test, type Mac } from "./mac";

const shows = (page: Page, id: number) => expect(card(page)).toHaveAttribute("data-id", String(id));
const panel = (page: Page) => page.getByRole("region", { name: "Filters" });
const query = (page: Page) => new URL(page.url()).search;

/** 1 and 2 are photos, 3 and 4 are videos, 5 and 6 are from the next day. 2 and 4 are not sure. */
function mix(mac: Mac) {
  for (const id of [3, 4]) mac.change(id, { kind: "video", seconds: 9 });
  for (const id of [5, 6]) mac.change(id, { taken: `2026-05-02T10:00:0${id}`, soft: id === 6 });
  for (const id of [2, 4]) mac.change(id, { votes: { 1: "maybe" } });
}

test.beforeEach(({ mac }) => mix(mac));

test("facets combine, count each other and live in the address", async ({ page }) => {
  await page.goto("/trips/1/sort");
  await shows(page, 1);
  await page.keyboard.press("f");
  await expect(panel(page).getByRole("button", { name: "Show 4 items" })).toBeVisible();
  await panel(page).getByLabel("Videos").check();
  await shows(page, 3);
  await expect(panel(page).getByRole("button", { name: "Show 1 video" })).toBeVisible();
  // Nothing else to sort on the 2nd is a video, so that day has nothing to offer.
  await expect(panel(page).getByLabel("Sat 2 May")).toBeDisabled();
  await panel(page).getByLabel("Not sure").check();
  await expect(panel(page).getByRole("button", { name: "Show 2 videos" })).toBeVisible();
  expect(query(page)).toBe("?choice=todo,maybe&type=video");
  await panel(page).getByRole("button", { name: "Show 2 videos" }).click();
  await expect(panel(page)).toBeHidden();
  await expect(page.getByText("Videos, to sort, not sure")).toBeVisible();
  await expect(page.getByText("2 left")).toBeVisible();

  await page.reload();
  await shows(page, 3);
  await expect(page.getByText("2 left")).toBeVisible();
  const clear = page.getByRole("button", { name: "Clear filters" });
  expect((await clear.boundingBox())!.width).toBeGreaterThanOrEqual(44);
  await clear.click();
  await expect(page.getByText("2 of 6 sorted")).toBeVisible();
  expect(query(page)).toBe("");
});

test("changing the filter part way stays on the photo, and undo reaches back across it", async ({ page, mac }) => {
  await page.goto("/trips/1/sort");
  await shows(page, 1);
  await page.keyboard.press("ArrowRight");
  await shows(page, 3);
  await page.keyboard.press("f");
  await panel(page).getByLabel("Videos").check();
  await expect(page.getByText("Videos, to sort", { exact: true })).toBeVisible();
  await shows(page, 3);
  await page.keyboard.press("Escape");
  await expect(panel(page)).toBeHidden();
  // Photo 1 isn't a video, but it's what was undone.
  await page.keyboard.press("z");
  await shows(page, 1);
  await expect.poll(() => mac.vote(1)).toBeNull();
  await page.keyboard.press("ArrowLeft");
  await shows(page, 3);
  await expect.poll(() => mac.vote(1)).toBe("reject");
});

test("with not sure, each photo passes once and undo restores the earlier choice", async ({ page, mac }) => {
  await page.goto("/trips/1/sort?choice=maybe");
  await shows(page, 2);
  await page.keyboard.press("ArrowDown");
  await shows(page, 4);
  await page.getByRole("button", { name: "Share", exact: true }).click();
  await expect(page.getByText("That's everything with these filters")).toBeVisible();
  await expect.poll(() => [mac.vote(2), mac.vote(4)]).toEqual(["maybe", "share"]);
  await page.getByRole("button", { name: "Undo" }).click();
  await shows(page, 4);
  await expect.poll(() => mac.vote(4)).toBe("maybe");
  await page.keyboard.press("z");
  await shows(page, 2);
});

test("an empty combination says which, and clears in one tap", async ({ page }) => {
  await page.goto("/trips/1/sort?choice=share&type=video&day=2026-05-02&nonsense=1");
  await expect(page.getByRole("heading", { name: "Nothing matches these filters" })).toBeVisible();
  await expect(page.getByRole("main").getByText("Videos, share, 2 May").last()).toBeVisible();
  await page.getByRole("main").getByRole("button", { name: "Clear filters" }).last().click();
  await shows(page, 1);
});

test("Back leaves sorting instead of undoing the filter, and coming back keeps it", async ({ page }) => {
  await page.goto("/trips/1");
  await page.getByRole("link", { name: /Fri 1 May/ }).click();
  await shows(page, 1);
  await expect(page.getByText("To sort, 1 May")).toBeVisible();
  await page.keyboard.press("f");
  await panel(page).getByLabel("Videos").check();
  await shows(page, 3);
  await panel(page).getByRole("button", { name: "Close filters" }).click();
  await page.goBack();
  await expect(page.getByRole("link", { name: "Keep sorting" })).toBeVisible();
  await page.goForward();
  await shows(page, 3);
  await expect(page.getByText("Videos, to sort, 1 May")).toBeVisible();
});

test("the grid shares the filter and hands it to sorting", async ({ page }) => {
  await page.goto("/trips/1/grid");
  await expect(page.getByText("6 items")).toBeVisible();
  await page.getByRole("button", { name: "Filters" }).click();
  await panel(page).getByLabel("May be blurry").check();
  await expect(page.getByRole("main").getByText("1 item", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Photo P1/ })).toBeHidden();
  await panel(page).getByRole("button", { name: "Show 1 item" }).click();
  await page.getByRole("link", { name: "Sort these" }).click();
  await shows(page, 6);
  expect(query(page)).toBe("?choice=all&blurry=1");
  await expect(page.getByText("May be blurry").first()).toBeVisible();
});

test("newest first", async ({ page }) => {
  await page.goto("/trips/1/sort");
  await shows(page, 1);
  await page.keyboard.press("f");
  await panel(page).getByLabel("Newest first").check();
  await page.keyboard.press("Escape");
  await shows(page, 1);
  await page.reload();
  await shows(page, 6);
  await page.keyboard.press("ArrowRight");
  await shows(page, 5);
});
