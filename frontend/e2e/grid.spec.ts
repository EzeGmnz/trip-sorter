import type { Page } from "@playwright/test";
import { expect, test } from "./mac";

const tile = (page: Page, id: number) => page.getByRole("button", { name: new RegExp(`^(Photo|Video) P${id}\\.jpg`) });

test("opens a photo where the choice can change, and Back closes it", async ({ page, mac, isMobile }) => {
  await page.goto("/trips/1");
  await page.getByRole("link", { name: "Grid" }).click();
  await tile(page, 2).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Album" }).click();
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
  await page.getByRole("button", { name: "Share" }).click();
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
  await page.getByRole("button", { name: "Album" }).click();
  await expect(page.getByText("Not saved yet, retrying")).toBeVisible();
  mac.offline = false;
  await page.reload();
  await expect(page.getByRole("button", { name: "Photo P6.jpg, Album" })).toBeVisible();
  await expect.poll(() => mac.items.filter((m) => mac.vote(m.id) === "album").length).toBe(6);
});

test("arrow keys move between photos", async ({ page, isMobile }) => {
  test.skip(isMobile, "For keyboards");
  await page.setViewportSize({ width: 600, height: 800 });
  await page.goto("/trips/1/grid");
  await expect(tile(page, 1)).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(tile(page, 1)).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(tile(page, 2)).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(tile(page, 6)).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog").getByText("P6.jpg").last()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(tile(page, 6)).toBeFocused();
});
