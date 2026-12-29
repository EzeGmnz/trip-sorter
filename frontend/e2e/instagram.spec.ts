import { expect, test } from "./mac";

test("what's made for Instagram is said first, with the owner's choices", async ({ page, mac }) => {
  mac.change(1, { votes: { 1: "share" } });
  mac.instagram = {
    ...mac.instagram,
    photos: 3,
    clips: [
      { id: 5, file: "waves.mov", seconds: 90, size: [1080, 1920], hdr: true, can_hdr: true, fast: false, slow: false, stories: 2, says: ["becomes 2 stories, because one has 60 seconds at most"] },
      { id: 6, file: "jump.mov", seconds: 4, size: [1080, 1920], hdr: false, can_hdr: false, fast: true, slow: false, stories: 1, says: [] },
    ],
  };
  await page.goto("/trips/1/finish");
  const part = page.getByRole("region", { name: "For Instagram" });
  await expect(part.getByText("Feed 1440 × 1800, Stories 1440 × 2560. Reels and video stories 1080 × 1920, HDR.")).toBeVisible();
  await expect(part.getByText("It becomes 2 stories, because one has 60 seconds at most.")).toBeVisible();
  await part.getByRole("button", { name: "Slow motion" }).click();
  await expect(part.getByRole("button", { name: "Slow motion" })).toHaveAttribute("aria-pressed", "true");
  await part.getByRole("button", { name: "Normal colors" }).click();
  await expect(part.getByText("1080 × 1920.")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
  await page.getByRole("button", { name: "Finish trip" }).click();
  await expect.poll(() => mac.requests.map((r) => r.body)).toEqual([{ id: 6, slow: true }, { by: "", hdr: false }]);
});

test("files that would come out better now are made again on request", async ({ page, mac }) => {
  mac.trip.finished = true;
  mac.change(1, { votes: { 1: "share" }, made: ["share", 1, null, ""] });
  mac.instagram = { ...mac.instagram, photos: 1, changed: 1 };
  await page.goto("/trips/1/finish");
  await expect(page.getByText("1 item would come out differently now. Finish again to update it. Files you edited there stay.")).toBeVisible();
  // It's said once, whatever else changed in Share.
  mac.shareChanged = true;
  await page.reload();
  await expect(page.getByText("You arranged the stories or the feed since you finished.")).toBeVisible();
  await expect(page.getByText("Share is out of date.")).toHaveCount(1);
  await expect(page.getByText("would come out differently")).toHaveCount(0);
});
