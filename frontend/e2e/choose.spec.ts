import type { Page } from "@playwright/test";
import { expect, test } from "./mac";

test("duplicates: keep the best, reject the rest", async ({ page, mac, isMobile }) => {
  test.skip(isMobile, "Every shot shows together on a Mac");
  for (const id of [1, 2, 3]) mac.change(id, { group: 5, sharp: id === 2 ? 0.9 : 0.1 });
  for (const id of [4, 5]) mac.change(id, { group: 6 });
  mac.groups = { 5: false, 6: false };
  await page.goto("/trips/1");
  await page.getByRole("link", { name: /Similar shots/ }).click();
  await expect(page.getByText("1 of 2")).toBeVisible();
  await expect(page.getByRole("button", { name: "Press the ones to keep" })).toBeDisabled();
  await page.keyboard.press("2");
  await expect(page.getByText("Sharpest")).toBeVisible();
  await page.getByRole("button", { name: "Keep 1, reject 2" }).click();
  await expect(page.getByText("2 of 2", { exact: true })).toBeVisible();
  expect(mac.sent("trips/1/groups/5")).toEqual([{ keep: [2], choice: "album" }]);

  await page.keyboard.press("1");
  await page.keyboard.press("2");
  await expect(page.getByRole("button", { name: "Keep all 2" })).toBeVisible();
  await page.keyboard.press("1");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Nothing left to choose")).toBeVisible();
  // It leads on instead of back.
  await expect(page.getByRole("link", { name: "Keep sorting 1 left" })).toHaveAttribute("href", "/trips/1/sort");
  expect(mac.sent("trips/1/groups/6")).toEqual([{ keep: [5], choice: "album" }]);
  await page.getByRole("button", { name: "All", exact: true }).click();
  await expect(page.getByText("1 of 2")).toBeVisible();
  await expect(page.getByRole("button", { name: "Keep 1, reject 2" })).toBeEnabled();
});

test("duplicates: the link from a photo opens its set, and zoom is shared", async ({ page, mac, isMobile }) => {
  for (const id of [1, 2]) mac.change(id, { group: 5 });
  for (const id of [3, 4, 5]) mac.change(id, { group: 6 });
  mac.groups = { 5: false, 6: false };
  mac.change(1, { votes: { 1: "album" } });
  mac.change(2, { votes: { 1: "album" } });
  await page.goto("/trips/1/sort");
  await page.getByRole("link", { name: "3 similar" }).click();
  await expect(page.getByRole("button", { name: "Back to sorting" })).toBeVisible();
  await page.keyboard.press("Space");
  await expect(page.getByTestId("zoomed")).toHaveCount(isMobile ? 2 : 3);
  if (isMobile) return;

  // A trackpad pinch over one of them zooms them all, and dragging moves them all.
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("zoomed")).toHaveCount(0);
  await page.getByAltText("P4.jpg").first().hover();
  await page.keyboard.down("Control");
  await page.mouse.wheel(0, -120);
  await page.keyboard.up("Control");
  const photos = page.getByTestId("zoomed").locator("img:first-child");
  await expect(photos).toHaveCount(3);
  const left = async () => Promise.all([0, 1, 2].map(async (i) => Math.round((await photos.nth(i).boundingBox())!.x)));
  const before = await left();
  const box = (await page.getByTestId("zoomed").nth(1).boundingBox())!;
  await page.mouse.move(box.x + 100, box.y + 100);
  await page.mouse.down();
  await page.mouse.move(box.x + 60, box.y + 100, { steps: 4 });
  await page.mouse.up();
  const after = await left();
  expect(after.map((x, i) => x - before[i])).toEqual([-40, -40, -40]);
  expect(mac.requests).toEqual([]);
});

test("compare: winners, an odd one out and undo", async ({ page, mac }) => {
  for (const id of [1, 2, 3]) mac.change(id, { votes: { 1: "maybe" } });
  await page.goto("/trips/1/compare");
  await expect(page.getByText("1 of 2")).toBeVisible();
  await page.getByRole("button", { name: "Keep P2.jpg" }).click();
  await expect(page.getByText("One left on its own")).toBeVisible();
  await expect.poll(() => [mac.vote(1), mac.vote(2)]).toEqual(["reject", "album"]);
  await page.keyboard.press("z");
  await expect(page.getByText("1 of 2")).toBeVisible();
  await expect.poll(() => [mac.vote(1), mac.vote(2)]).toEqual(["maybe", "maybe"]);
  await page.getByRole("button", { name: "Keep both" }).click();
  await page.getByRole("button", { name: "Skip" }).click();
  await expect(page.getByText("That was the last pair")).toBeVisible();
  await expect.poll(() => [1, 2, 3].map((id) => mac.vote(id))).toEqual(["album", "album", "maybe"]);
});

test("compare: the next pairs load before anyone gets to them", async ({ page, mac }) => {
  for (const id of [1, 2, 3, 4]) mac.change(id, { votes: { 1: "maybe" } });
  const early = Promise.all([3, 4].map((id) => page.waitForRequest((r) => new RegExp(`/files/${id}/(view|phone)`).test(r.url()))));
  await page.goto("/trips/1/compare");
  await early;
  await expect(page.getByText("1 of 2")).toBeVisible();
  expect(mac.requests).toEqual([]);
});

test("duplicates: a set can be undone, from the keyboard or at the end", async ({ page, mac, isMobile }) => {
  test.skip(isMobile, "The pair view has its own");
  for (const id of [1, 2]) mac.change(id, { group: 5 });
  for (const id of [3, 4]) mac.change(id, { group: 6 });
  mac.change(2, { votes: { 1: "maybe" } });
  mac.groups = { 5: false, 6: false };
  await page.goto("/trips/1/duplicates");
  await expect(page.getByRole("button", { name: "Undo the last set" })).toBeDisabled();
  await page.keyboard.press("1");
  await page.keyboard.press("Enter");
  await expect(page.getByText("2 of 2")).toBeVisible();
  await page.keyboard.press("z");
  await expect(page.getByText("1 of 2")).toBeVisible();
  await expect.poll(() => [mac.vote(1), mac.vote(2), mac.groups[5]]).toEqual([null, "maybe", false]);
  // What was ticked is still ticked.
  await page.keyboard.press("Enter");
  await expect(page.getByText("2 of 2")).toBeVisible();
  await page.getByRole("button", { name: "Reject all" }).click();
  await expect(page.getByText("Nothing left to choose")).toBeVisible();
  await page.getByRole("button", { name: "Undo the last set" }).click();
  await expect(page.getByText("2 of 2")).toBeVisible();
  await expect.poll(() => [mac.vote(3), mac.vote(4)]).toEqual([null, null]);
});

test("duplicates: keeps its place when more photos are added", async ({ page, mac }) => {
  for (const id of [1, 2]) mac.change(id, { group: 5 });
  for (const id of [3, 4]) mac.change(id, { group: 6 });
  mac.groups = { 5: false, 6: false };
  await page.goto("/trips/1/duplicates");
  await page.getByRole("button", { name: "Skip this set" }).click();
  await expect(page.getByText("2 of 2", { exact: true })).toBeVisible();
  // The set on screen gained a photo, so the Mac made it again.
  for (const id of [3, 4, 5]) mac.change(id, { group: 9 });
  mac.groups = { 5: false, 9: false };
  await page.waitForTimeout(2100);
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(
    page
      .getByRole("button", { name: /P5\.jpg/ })
      .or(page.getByRole("button", { name: "Open shot 3" }))
      .first(),
  ).toBeVisible();
  await expect(page.getByText("2 of 2", { exact: true })).toBeVisible();
});

test("photos can be turned while choosing between them", async ({ page, mac }) => {
  for (const id of [1, 2]) mac.change(id, { group: 5, votes: { 1: "maybe" } });
  mac.groups = { 5: false };
  await page.goto("/trips/1/duplicates");
  await page.getByRole("button", { name: "Turn P1.jpg right" }).click();
  await expect.poll(() => mac.items[0].v).toBe(2);
  await page.getByAltText("P2.jpg").first().hover();
  await page.keyboard.press("r");
  await expect.poll(() => mac.sent("media/rotate").length).toBe(2);
  expect(mac.sent("media/rotate")[1]).toEqual({ ids: [2], turns: 1 });
  expect(mac.sent("trips/1/groups/5")).toEqual([]);
  await page.goto("/trips/1/compare");
  await page.getByRole("button", { name: "Turn P2.jpg right" }).click();
  await expect.poll(() => mac.sent("media/rotate").at(-1)).toEqual({ ids: [2], turns: 1 });
  await expect(page.getByText("1 of 1")).toBeVisible();
});

test("compare: a skipped pair stays as it was, and nothing is off the screen in landscape", async ({ page, mac }) => {
  await page.setViewportSize({ width: 734, height: 343 });
  for (const id of [1, 2, 3, 4]) mac.change(id, { votes: { 1: "maybe" } });
  await page.goto("/trips/1/compare");
  await expect(page.getByText("The other is a No.")).toBeVisible();
  for (const name of ["Keep both", "Reject both", "Skip", "Undo"]) await expect(page.getByRole("button", { name })).toBeInViewport({ ratio: 1 });
  for (const n of [1, 2]) await expect(page.getByRole("button", { name: `Keep P${n}.jpg` })).toBeInViewport({ ratio: 1 });
  await page.getByRole("button", { name: "Skip" }).click();
  await expect(page.getByText("2 of 2")).toBeVisible();
  await page.keyboard.press("z");
  await expect(page.getByText("1 of 2")).toBeVisible();
  expect(mac.requests).toEqual([]);
});

test.describe("two at a time on a phone", () => {
  test.use({ viewport: { width: 390, height: 780 } });
  const compared = (page: Page) => page.locator("figure[data-shot]");
  const pair = async (page: Page) => compared(page).evaluateAll((all) => all.map((f) => Number(f.getAttribute("data-shot"))));

  test("the winner stays, the result shows first, and nothing is saved before confirming", async ({ page, mac }) => {
    for (const id of [1, 2, 3, 4]) mac.change(id, { group: 5, sharp: id === 3 ? 0.9 : 0.1 });
    for (const id of [5, 6]) mac.change(id, { group: 6 });
    mac.groups = { 5: false, 6: false };
    await page.goto("/trips/1/duplicates");
    await expect.poll(() => pair(page)).toEqual([1, 2]);
    await expect(page.getByText("2 of 4 shots")).toBeVisible();
    await page.getByRole("button", { name: "Keep P1.jpg" }).click();
    await expect.poll(() => pair(page)).toEqual([1, 3]);
    await expect(compared(page).nth(1).getByText("Sharpest")).toBeVisible();
    await page.getByRole("button", { name: "Keep both" }).click();
    await expect.poll(() => pair(page)).toEqual([4, 3]);
    // A step back inside the set, then on again.
    await page.getByRole("button", { name: "Undo the last pick" }).click();
    await expect.poll(() => pair(page)).toEqual([1, 3]);
    await page.getByRole("button", { name: "Keep both" }).click();
    await page.getByRole("button", { name: "Keep P3.jpg" }).click();
    const confirm = page.getByRole("button", { name: "Keep 2, reject 2" });
    await expect(confirm).toBeInViewport({ ratio: 1 });
    // Any of them can still change.
    await page.getByRole("button", { name: "Keep P4.jpg" }).click();
    await page.getByRole("button", { name: "Keep P1.jpg" }).click();
    expect(mac.requests).toEqual([]);
    await page.getByRole("button", { name: "Share", exact: true }).click();
    await confirm.click();
    await expect.poll(() => pair(page)).toEqual([5, 6]);
    expect(mac.sent("trips/1/groups/5")).toEqual([{ keep: [3, 4], choice: "share" }]);
    // The set comes back as it was confirmed.
    await page.getByRole("button", { name: "Undo the last set" }).click();
    await expect(page.getByRole("button", { name: "Keep 2, reject 2" })).toBeVisible();
    await expect.poll(() => mac.vote(3)).toBeNull();
  });

  test("any shot opens from the strip and can change there", async ({ page, mac }) => {
    for (const id of [1, 2, 3]) mac.change(id, { group: 5 });
    mac.groups = { 5: false };
    await page.goto("/trips/1/duplicates");
    await page.getByRole("button", { name: "Reject both" }).click();
    await expect.poll(() => pair(page)).toEqual([3]);
    await page.getByRole("button", { name: "Open shot 1, rejected" }).click();
    await expect(page.getByTestId("solo")).toBeVisible();
    // The buttons under the photo stand free of it.
    const [photo, back] = await Promise.all([page.getByTestId("solo"), page.getByRole("button", { name: "Back to comparing" })].map((l) => l.boundingBox()));
    expect(back!.y - photo!.y - photo!.height).toBeGreaterThanOrEqual(8);
    await page.getByRole("button", { name: "Keep P1.jpg" }).click();
    await page.getByRole("button", { name: "Back to comparing" }).click();
    await expect.poll(() => pair(page)).toEqual([3]);
    await page.getByRole("button", { name: "Reject", exact: true }).click();
    await page.getByRole("button", { name: "Keep 1, reject 2" }).click();
    await expect(page.getByText("Nothing left to choose")).toBeVisible();
    expect(mac.sent("trips/1/groups/5")).toEqual([{ keep: [1], choice: "album" }]);
  });

  test("a tap keeps a photo, and both zoom and move together", async ({ page, mac, isMobile }) => {
    for (const id of [1, 2]) mac.change(id, { group: 5 });
    mac.groups = { 5: false };
    await page.goto("/trips/1/duplicates");
    await expect.poll(() => pair(page)).toEqual([1, 2]);
    await page.keyboard.press("Space");
    await expect(page.getByTestId("zoomed")).toHaveCount(2);
    const lefts = () =>
      page
        .getByTestId("zoomed")
        .locator("img:first-child")
        .evaluateAll((all) => all.map((i) => Math.round(i.getBoundingClientRect().x)));
    const before = await lefts();
    const box = (await page.getByTestId("zoomed").first().boundingBox())!;
    await page.mouse.move(box.x + 150, box.y + 80);
    await page.mouse.down();
    await page.mouse.move(box.x + 110, box.y + 80, { steps: 4 });
    await page.mouse.up();
    expect((await lefts()).map((x, i) => x - before[i])).toEqual([-40, -40]);
    await page.keyboard.press("Escape");
    const second = (await compared(page).nth(1).boundingBox())!;
    const at = [second.x + second.width / 2, second.y + 60] as const;
    if (isMobile) await page.touchscreen.tap(...at);
    else await page.mouse.click(...at);
    await expect(page.getByRole("button", { name: "Keep 1, reject 1" })).toBeVisible();
    await expect(page.getByTestId("result").locator("li[data-kept=true]")).toHaveAttribute("data-shot", "2");
  });

  for (const [name, size] of [
    ["portrait", { width: 375, height: 667 }],
    ["landscape", { width: 734, height: 343 }],
  ] as const)
    for (const n of [2, 3, 13])
      test(`${n} shots fit in ${name}`, async ({ page, mac }) => {
        await page.setViewportSize(size);
        mac.items = Array.from({ length: n }, (_, i) => mac.item(i + 1, { group: 5 }));
        mac.groups = { 5: false };
        await page.goto("/trips/1/duplicates");
        await expect(compared(page)).toHaveCount(2);
        const boxes = await compared(page).evaluateAll((all) => all.map((f) => f.getBoundingClientRect().toJSON() as DOMRect));
        expect(boxes[0].top === boxes[1].top).toBe(name === "landscape");
        for (const label of ["Keep P1.jpg", "Keep P2.jpg", "Keep both", "Reject both", "Skip this set"]) await expect(page.getByRole("button", { name: label })).toBeInViewport({ ratio: 1 });
        for (let i = 0; (await compared(page).count()) > 0; i++) {
          expect(i).toBeLessThan(n);
          await page.keyboard.press("1");
          await page.waitForTimeout(50);
        }
        await expect(page.getByRole("button", { name: `Keep 1, reject ${n - 1}` })).toBeInViewport({ ratio: 1 });
        await expect(page.getByRole("button", { name: /^Open shot/ })).toHaveCount(name === "landscape" ? n : 2 * n);
        // Nothing covers anything else.
        const [all, album] = await Promise.all(["All", "Album"].map((label) => page.getByRole("button", { name: label, exact: true }).boundingBox()));
        expect(album!.y).toBeGreaterThanOrEqual(all!.y + all!.height);
      });
});

test("a set someone else started on in a split deck says what they decided", async ({ page, mac }) => {
  await page.setViewportSize({ width: 390, height: 780 });
  mac.split();
  for (const id of [1, 2, 3]) mac.change(id, { group: 5 });
  mac.groups = { 5: false };
  mac.decide(2, 2, "album");
  await page.goto("/trips/1/duplicates");
  await page.getByRole("button", { name: "Keep P3.jpg" }).click();
  await expect(page.getByTestId("result").getByText("Alex: Album")).toBeVisible();
  await page.getByRole("button", { name: "Keep 1, reject 1" }).click();
  await expect(page.getByText("Nothing left to choose")).toBeVisible();
  expect(mac.items.slice(0, 3).map((m) => [m.decided?.choice, m.decided?.by])).toEqual([
    ["reject", 1],
    ["album", 2],
    ["album", 1],
  ]);
});
