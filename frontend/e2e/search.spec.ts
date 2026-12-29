import type { Page } from "@playwright/test";
import { card, expect, test } from "./mac";

const query = (page: Page) => new URL(page.url()).search;
const tiles = (page: Page) => page.locator("li[data-id]").evaluateAll((all) => all.map((li) => Number((li as HTMLElement).dataset.id)));
async function look(page: Page, text: string) {
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.getByRole("searchbox", { name: "Search the photos" }).fill(text);
  await page.keyboard.press("Enter");
}

test("a name and what a photo shows are found together, and can be sorted and opened again", async ({ page, mac }) => {
  mac.found = [{ id: 7, name: "Ana", of: [2, 4, 5] }];
  for (const id of [2, 4, 5]) mac.change(id, { who: [7] });
  mac.shows = { beach: [5, 3, 2] };
  await page.goto("/trips/1/grid");
  await look(page, "ana beach");
  await expect.poll(() => tiles(page)).toEqual([5, 2]);
  expect(query(page)).toBe("?who=7&find=beach");
  await expect(page.getByText("Best match first. Some won't match.")).toBeVisible();
  await page.reload();
  await expect.poll(() => tiles(page)).toEqual([5, 2]);
  await page.getByRole("link", { name: "Sort these" }).click();
  await expect(card(page)).toHaveAttribute("data-id", "5");
  await page.keyboard.press("ArrowRight");
  await expect(card(page)).toHaveAttribute("data-id", "2");
  await expect.poll(() => mac.vote(5)).toBe("album");
  // The words are only ever in the body of a request.
  expect(mac.sent("trips/1/search")).toContainEqual({ words: "beach" });
});

test("a search that finds nothing says so, and shows the closest only when asked", async ({ page }) => {
  await page.goto("/trips/1/grid");
  await look(page, "giraffe");
  await expect(page.getByRole("heading", { name: "Nothing found for “giraffe”" })).toBeVisible();
  await page.getByRole("button", { name: "Show the closest" }).click();
  await expect.poll(() => tiles(page)).toHaveLength(6);
  expect(query(page)).toBe("?find=giraffe&more=1");
});

test("what was found is put together under its name, without the ones that don't belong", async ({ page, mac }) => {
  mac.shows = { "portugal tiles": [1, 2, 3] };
  await page.goto("/trips/1/grid?find=portugal+tiles");
  await page.getByRole("button", { name: "Put together" }).click();
  await expect(page.getByText("3 selected")).toBeVisible();
  await page.getByRole("button", { name: /^Photo P2/ }).click();
  await page.getByRole("button", { name: "Collection", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "New collection" })).toHaveValue("Portugal tiles");
  await page.getByRole("button", { name: "Add" }).click();
  await expect(page.getByText("2 items put in Portugal tiles")).toBeVisible();
  expect(mac.items.filter((m) => m.in.length).map((m) => m.id)).toEqual([1, 3]);
  expect(mac.items.every((m) => !Object.keys(m.votes).length)).toBe(true);

  await page.goto("/trips/1");
  await page.getByRole("link", { name: "Portugal tiles 2 items" }).click();
  await expect.poll(() => tiles(page)).toEqual([1, 3]);
  await page.getByRole("button", { name: "Edit" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("checkbox", { name: /Own section/ }).uncheck();
  await expect.poll(() => mac.collections[0].section).toBe(false);
  await dialog.getByRole("button", { name: "Remove" }).click();
  await page.getByRole("button", { name: "Remove collection" }).click();
  await expect.poll(() => tiles(page)).toHaveLength(6);
  expect(mac.collections).toEqual([]);
});

test("someone can be named from the search", async ({ page, mac }) => {
  mac.finding = { state: "done", done: 6, total: 6, error: "" };
  mac.found = [{ id: 7, name: "", of: [2, 5] }];
  await page.goto("/trips/1/grid");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.getByRole("searchbox").fill("marta");
  await page.getByRole("button", { name: /Someone called marta/ }).click();
  await page.getByRole("button", { name: "Marta, in 2 photos" }).click();
  await expect.poll(() => tiles(page)).toEqual([2, 5]);
  expect(query(page)).toBe("?who=7");
  expect(mac.sent("trips/1/who")).toContainEqual({ action: "name", who: 7, name: "Marta" });
});

test("it opens with a key, asks before downloading, and names work without it", async ({ page, mac }) => {
  mac.search = { on: false, left: 0, size: 659, job: null };
  await page.goto("/trips/1/grid");
  await expect(page.locator("li[data-id]").first()).toBeVisible();
  await page.keyboard.press("/");
  await expect(page.getByText(/downloads 659 MB/)).toBeVisible();
  expect(mac.sent("trips/1/search").filter((b) => b.action)).toEqual([]);
  await page.getByRole("button", { name: "Turn on" }).click();
  await expect(page.getByText("120 of 659 MB")).toBeVisible();
  await page.getByRole("searchbox").fill("p3");
  await page.keyboard.press("Enter");
  await expect.poll(() => tiles(page)).toEqual([]);
  await page.keyboard.press("/");
  await page.getByRole("searchbox").fill("p3.jpg");
  await page.keyboard.press("Enter");
  await expect.poll(() => tiles(page)).toEqual([3]);
});

test("someone who isn't the owner searches by name only", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  mac.shows = { tiles: [1] };
  await page.goto("/trips/1/grid?find=tiles");
  await expect(page.getByText(/Only the trip owner can search by what photos show/)).toBeVisible();
  expect(mac.sent("trips/1/search")).toEqual([]);
  await expect(page.getByRole("button", { name: "Put together" })).toBeHidden();
});

test("finding nothing leads to searching what photos show while that's off", async ({ page, mac }) => {
  mac.search = { on: false, left: 0, size: 659, job: null };
  await page.goto("/trips/1/grid?find=giraffe");
  await page.getByRole("button", { name: "Search what photos show" }).click();
  await expect(page.getByRole("button", { name: "Turn on" })).toBeVisible();
  // Only the owner's own press downloads anything.
  expect(mac.sent("trips/1/search").filter((b) => b.action)).toEqual([]);
});
