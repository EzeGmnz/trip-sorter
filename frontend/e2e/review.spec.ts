import { card, expect, test } from "./mac";
import type { Page } from "@playwright/test";

const shows = (page: Page, id: number) => expect(card(page)).toHaveAttribute("data-id", String(id));
const review = (page: Page) => page.getByRole("region", { name: "Each other's choices" });
const FRIEND = 2;

test("each person looks through what the other picked, and only changes their own vote", async ({ page, mac }) => {
  mac.change(1, { votes: { 1: "reject", 2: "album" } });
  mac.change(2, { votes: { 1: "maybe", 2: "share" } });
  mac.change(3, { votes: { 1: "album", 2: "reject" } });
  mac.change(4, { votes: { 1: "album", 2: "share" } });
  mac.change(5, { votes: { 2: "album" } });
  await page.goto("/trips/1");
  for (const name of ["Alex picked, I didn't 2", "I picked, Alex didn't 1", "Not sure 1", "We disagree 4", "Everyone's picks 5"]) await expect(review(page).getByRole("link", { name, exact: true })).toBeVisible();
  await review(page).getByRole("link", { name: "Alex picked, I didn't 2" }).click();
  await shows(page, 1);
  await expect(page.getByText("Alex: Album")).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await shows(page, 2);
  await page.keyboard.press("ArrowLeft");
  await expect(page.getByText("That's everything with these filters")).toBeVisible();
  await expect
    .poll(() => [mac.items[0].votes, mac.items[1].votes])
    .toEqual([
      { 1: "album", 2: "album" },
      { 1: "reject", 2: "share" },
    ]);
  // Back in the same list after a refresh.
  await page.reload();
  await shows(page, 2);
});

test("someone else's votes stay hidden in every list until you've voted", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  mac.change(1, { votes: { 1: "album" } });
  mac.change(2, { votes: { 1: "album", 2: "reject" } });
  await page.goto("/trips/1");
  await expect(review(page).getByRole("link", { name: "Sam picked, I didn't 1" })).toBeVisible();
  await expect(review(page).getByRole("link", { name: "Everyone's picks 1" })).toBeVisible();
  await review(page).getByRole("link", { name: "Everyone's picks, in the grid" }).click();
  await expect(page.getByRole("button", { name: /^Photo/ })).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Photo P2.jpg, No, Sam" })).toBeVisible();
});

test("in a split deck, the other person's rejections are rescued or confirmed", async ({ page, mac }) => {
  mac.split();
  for (const id of [1, 2]) mac.decide(id, FRIEND, "reject");
  mac.decide(3, FRIEND, "album");
  await page.goto("/trips/1/finish");
  await expect(page.getByText("2 rejects were decided or kept by someone else. They can't go to the Trash until you look and say no too.")).toBeVisible();
  await page.getByRole("link", { name: "Review them" }).click();
  await shows(page, 1);
  await expect(page.getByText("Alex: No")).toBeVisible();
  await expect(page.getByTestId("overtaken")).toBeHidden();
  await page.keyboard.press("ArrowRight");
  await shows(page, 2);
  await page.keyboard.press("ArrowLeft");
  await expect(page.getByText("That's everything with these filters")).toBeVisible();
  await expect.poll(() => [mac.items[0].decided?.by, mac.items[0].decided?.choice]).toEqual([1, "album"]);
  // Agreeing leaves the decision with whoever made it, and records the owner's own no.
  await expect.poll(() => mac.items[1].votes).toEqual({ 1: "reject", 2: "reject" });
  expect(mac.items[1].decided?.by).toBe(FRIEND);
  await page.keyboard.press("z");
  await shows(page, 2);
  await expect.poll(() => mac.items[1].votes).toEqual({ 2: "reject" });
  await page.keyboard.press("z");
  await shows(page, 1);
  await expect.poll(() => mac.items[0].decided).toMatchObject({ by: FRIEND, choice: "reject" });
});

test("a photo that leaves a list because of someone else stays on screen", async ({ page, mac }) => {
  for (const id of [1, 2]) mac.change(id, { votes: { 1: "reject", 2: "album" } });
  await page.goto("/trips/1/sort?choice=all&theypicked=1");
  await shows(page, 1);
  mac.change(1, { votes: { 1: "reject", 2: "reject" } });
  await expect(page.getByText("Alex: No")).toBeVisible();
  await shows(page, 1);
});

test("one that someone kept and then let go of can be found, and a new no settles it", async ({ page, mac }) => {
  mac.change(1, { votes: { 1: "reject", 2: "maybe" }, rescued: true });
  await page.goto("/trips/1/sort?choice=all&theypicked=1");
  await shows(page, 1);
  await page.keyboard.press("ArrowLeft");
  await expect.poll(() => mac.requests.filter((r) => r.path.endsWith("/vote")).length).toBe(1);
  await expect(page.getByText("That's everything with these filters")).toBeVisible();
});

test("Finish says which rejects can't go to the Trash yet", async ({ page, mac }) => {
  mac.trip.finished = true;
  mac.space.rejected_unconfirmed = 1;
  await page.goto("/trips/1/finish");
  await expect(page.getByText("Someone else kept 1 photo you said no to. It can't go to the Trash until you look and say no too.")).toBeVisible();
});
