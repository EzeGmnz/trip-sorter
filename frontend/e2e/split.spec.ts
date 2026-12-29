import { card, drag, expect, test } from "./mac";
import type { Page } from "@playwright/test";

const shows = (page: Page, id: number) => expect(card(page)).toHaveAttribute("data-id", String(id));
const notice = (page: Page) => page.getByRole("alert").filter({ hasText: /\S/ });
const FRIEND = 2;

test("the owner splits the deck, and going back loses no vote", async ({ page, mac }) => {
  mac.change(1, { votes: { 1: "album", 2: "reject" } });
  mac.change(2, { votes: { 2: "share" } });
  await page.goto("/trips/1");
  await page.getByRole("radio", { name: /Split the deck/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("It starts from your 1 choice. 1 more comes from someone else")).toBeVisible();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  expect(mac.mode).toBe("everyone");
  await page.getByRole("radio", { name: /Split the deck/ }).click();
  await dialog.getByRole("button", { name: "Split the deck" }).click();
  await expect(page.getByText("4 of 6 left to sort")).toBeVisible();
  await expect(page.getByRole("radio", { name: /Split the deck/ })).toBeChecked();
  await page.getByRole("radio", { name: /Everyone reviews everything/ }).click();
  await dialog.getByRole("button", { name: "Change" }).click();
  await expect(page.getByText("5 of 6 left to sort")).toBeVisible();
  expect(mac.items[0].votes).toEqual({ 1: "album", 2: "reject" });
});

test("only the owner can change how a trip is reviewed", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  await page.goto("/trips/1");
  await expect(page.getByText("Everyone reviews everything. Each person goes")).toBeVisible();
  await expect(page.getByRole("radio")).toHaveCount(0);
});

test("a photo someone else decides leaves the deck, but never from under a finger", async ({ page, mac }) => {
  mac.split();
  await page.goto("/trips/1/sort");
  await shows(page, 1);
  mac.decide(2, FRIEND, "album");
  await expect(page.getByText("1 of 6 sorted")).toBeVisible();
  await shows(page, 1);
  mac.decide(1, FRIEND, "reject");
  await expect(page.getByTestId("overtaken")).toHaveText("Alex chose No. Swipe to go on.");
  await shows(page, 1);
  // The next swipe only moves on, whichever way it goes.
  await drag(page, 220, 0);
  await shows(page, 3);
  await expect(page.getByTestId("overtaken")).toBeHidden();
  await page.waitForTimeout(300);
  expect(mac.requests).toEqual([]);
  expect(mac.items[0].decided?.choice).toBe("reject");
});

test("one decided in the middle of a drag stays put and isn't changed", async ({ page, mac }) => {
  mac.split();
  await page.goto("/trips/1/sort");
  await shows(page, 1);
  const box = (await card(page).boundingBox())!;
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 180, y, { steps: 5 });
  mac.decide(1, FRIEND, "reject");
  await expect(page.getByTestId("overtaken")).toHaveText("Alex chose No. Swipe to go on.");
  await expect(page.getByTestId("hint")).toBeHidden();
  await shows(page, 1);
  await page.mouse.up();
  await shows(page, 2);
  expect(mac.requests).toEqual([]);

  // This phone hasn't heard of the next one yet. The Mac keeps the first decision and says so.
  mac.decide(2, FRIEND, "reject");
  await page.keyboard.press("ArrowRight");
  await shows(page, 3);
  await expect(notice(page)).toContainText("Alex had already chosen No for that one, so it stays.");
  expect(mac.items[0].decided).toMatchObject({ choice: "reject", by: FRIEND });
});

test("each person gets different photos, and gets the others' when they leave", async ({ page, mac }) => {
  mac.split();
  mac.others = [1, 2, 3, 4];
  await page.goto("/trips/1/sort");
  await shows(page, 5);
  // At once, before someone else can be dealt the same ones.
  await expect.poll(() => mac.holding, { timeout: 1000 }).toEqual([5, 6]);
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("heading", { name: "Nothing left for you right now" })).toBeVisible();
  await expect(page.getByText("4 photos are with someone else.")).toBeVisible();
  mac.others = [];
  await shows(page, 1);
});

test("not sure passes a photo on, and two of them leave it to the owner", async ({ page, mac }) => {
  mac.split();
  mac.change(2, { votes: { 2: "maybe" } });
  await page.goto("/trips/1/sort");
  await shows(page, 1);
  await page.keyboard.press("ArrowDown");
  await shows(page, 2);
  await expect.poll(() => mac.items[0].votes).toEqual({ 1: "maybe" });
  expect(mac.items[0].stuck).toBe(false);
  await page.keyboard.press("ArrowDown");
  await expect.poll(() => mac.items[1].stuck).toBe(true);
  await page.goto("/trips/1");
  await page.getByRole("link", { name: "Compare 1 not sure" }).click();
  await page.getByRole("button", { name: "Album P2.jpg" }).click();
  await expect.poll(() => mac.items[1].decided?.choice).toBe("album");
  // The first one is still going round, so it isn't the owner's to settle yet.
  await expect(page.getByText("That was the last pair")).toBeVisible();
  await page.keyboard.press("z");
  await expect.poll(() => [mac.items[1].decided, mac.items[1].stuck]).toEqual([null, true]);
});

test("choices made offline never replace a decision, and one message covers them all", async ({ page, mac }) => {
  mac.split();
  await page.goto("/trips/1/sort");
  await shows(page, 1);
  await page.waitForTimeout(500);
  mac.offline = true;
  for (const [key, next] of [
    ["ArrowRight", 2],
    ["ArrowRight", 3],
    ["ArrowRight", 4],
  ] as const) {
    await page.keyboard.press(key);
    await shows(page, next);
  }
  await expect(page.getByText("Not saved yet, retrying")).toBeVisible();
  for (const id of [1, 2]) mac.decide(id, FRIEND, "reject");
  mac.offline = false;
  await expect(notice(page)).toContainText("2 photos were already decided by someone else, so they stay as they were.");
  expect([1, 2, 3].map((id) => mac.items[id - 1].decided?.choice)).toEqual(["reject", "reject", "album"]);
  await expect(page.getByText("3 of 6 sorted")).toBeVisible();
});

test("undo takes back your own decision, unless someone changed it since", async ({ page, mac }) => {
  mac.split();
  await page.goto("/trips/1/sort");
  await shows(page, 1);
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowLeft");
  await shows(page, 3);
  await expect.poll(() => mac.items[1].decided?.choice).toBe("reject");
  mac.decide(2, FRIEND, "album");
  await expect(page.getByText("2 of 6 sorted")).toBeVisible();
  await page.waitForTimeout(2200);
  await page.keyboard.press("z");
  await expect(notice(page)).toContainText("Alex chose Album for that one, so it stays.");
  await shows(page, 3);
  await page.keyboard.press("z");
  await shows(page, 1);
  await expect.poll(() => mac.items[0].decided).toBeNull();
  expect(mac.items[1].decided?.choice).toBe("album");
});

test("the grid changes a decision on purpose, says whose it was, and undoes it", async ({ page, mac }) => {
  mac.split();
  mac.decide(2, FRIEND, "reject");
  await page.goto("/trips/1/grid?photo=2");
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Alex: No")).toBeVisible();
  await dialog.getByRole("button", { name: "Album", exact: true }).click();
  await expect.poll(() => mac.items[1].decided).toMatchObject({ choice: "album", by: 1 });
  await dialog.getByRole("button", { name: "Undo" }).click();
  await expect.poll(() => mac.items[1].decided).toMatchObject({ choice: "reject", by: FRIEND });
  await expect(dialog.getByText("Alex: No")).toBeVisible();
});

test("a set of similar shots leaves the ones someone else decided", async ({ page, mac }) => {
  mac.split();
  for (const id of [1, 2, 3]) mac.change(id, { group: 5 });
  mac.groups = { 5: false };
  mac.decide(1, FRIEND, "reject");
  await page.goto("/trips/1/duplicates");
  await expect(page.getByText("1 of 1")).toBeVisible();
  await page.getByRole("button", { name: "Keep P2.jpg" }).click();
  await page.getByRole("button", { name: "Keep 1, reject 1" }).click();
  await expect(page.getByText("Nothing left to choose")).toBeVisible();
  expect(mac.items.slice(0, 3).map((m) => [m.decided?.choice, m.decided?.by])).toEqual([
    ["reject", 2],
    ["album", 1],
    ["reject", 1],
  ]);
});
