import { card, drag, expect, test } from "./mac";

const at = (id: number) => ({ "data-id": String(id) });

async function expectCard(page: Parameters<typeof card>[0], id: number) {
  await expect(card(page)).toHaveAttribute("data-id", at(id)["data-id"]);
}

test("dragging in each direction makes a choice", async ({ page, mac }) => {
  await page.goto("/trips/1");
  await page.getByRole("link", { name: "Start sorting" }).click();
  await expectCard(page, 1);
  await drag(page, 220, 10);
  await expectCard(page, 2);
  await drag(page, 0, -260);
  await expectCard(page, 3);
  await drag(page, 10, 260);
  await expectCard(page, 4);
  await drag(page, -220, 0);
  await expectCard(page, 5);
  await expect(page.getByText("4 of 6 sorted")).toBeVisible();
  await expect.poll(() => [1, 2, 3, 4].map((id) => mac.vote(id))).toEqual(["album", "share", "maybe", "reject"]);
});

test("a drag shows where it leads, and a small one springs back", async ({ page, mac }) => {
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  const box = (await card(page).boundingBox())!;
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 180, y, { steps: 5 });
  await expect(page.getByTestId("hint")).toHaveText("Album");
  await page.mouse.move(x + 20, y, { steps: 5 });
  await expect(page.getByTestId("hint")).toBeHidden();
  await page.waitForTimeout(150);
  await page.mouse.up();
  await expectCard(page, 1);
  await expect(card(page)).toHaveCSS("transform", "none");
  expect(mac.requests).toEqual([]);
});

test.describe("by touch", () => {
  test.use({ hasTouch: true });

  test("a flick is enough", async ({ page, mac, browserName }) => {
    test.skip(browserName !== "chromium", "Only Chrome can send real touch movement from a test");
    await page.goto("/trips/1/sort");
    await expectCard(page, 1);
    const touch = await page.context().newCDPSession(page);
    const box = (await card(page).boundingBox())!;
    const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
    const send = (type: "touchStart" | "touchMove" | "touchEnd", dy: number) =>
      touch.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y: y + dy }] });
    await send("touchStart", 0);
    for (const dy of [-20, -40, -60]) await send("touchMove", dy);
    await send("touchEnd", 0);
    await expectCard(page, 2);
    await expect.poll(() => mac.vote(1)).toBe("share");
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
  });
});

test("arrow keys choose and Z takes it back", async ({ page, mac }) => {
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  await page.keyboard.press("ArrowRight");
  await expectCard(page, 2);
  await page.keyboard.press("ArrowUp");
  await expectCard(page, 3);
  await page.keyboard.press("z");
  await expectCard(page, 2);
  await page.keyboard.press("Meta+z");
  await expectCard(page, 1);
  await expect.poll(() => [mac.vote(1), mac.vote(2)]).toEqual([null, null]);
  await expect(page.getByText("0 of 6 sorted")).toBeVisible();
});

test("the buttons do the same, and undo restores an earlier choice", async ({ page, mac }) => {
  mac.change(1, { votes: { 1: "maybe" } });
  await page.goto("/trips/1/sort");
  await expectCard(page, 2);
  await page.getByRole("button", { name: /Filter/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: /^Not sure/ }).click();
  await expectCard(page, 1);
  await page.getByRole("button", { name: "Share" }).click();
  await expect(page.getByText("That's everything in Not sure")).toBeVisible();
  await expect.poll(() => mac.vote(1)).toBe("share");
  await page.getByRole("button", { name: "Undo" }).click();
  await expectCard(page, 1);
  await expect.poll(() => mac.vote(1)).toBe("maybe");
});

test("Space zooms to the subject and loads the full photo only then", async ({ page }) => {
  const full: string[] = [];
  page.on("request", (r) => r.url().includes("/full") && full.push(r.url()));
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  await page.waitForTimeout(300);
  expect(full).toEqual([]);
  await page.keyboard.press("Space");
  await expect(page.getByTestId("zoomed")).toBeVisible();
  await expect.poll(() => full.length).toBe(1);
  await page.getByTestId("zoomed").click();
  await expect(page.getByTestId("zoomed")).toBeHidden();
});

test("votes made offline wait, survive a reload and are sent later", async ({ page, mac }) => {
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  await page.waitForTimeout(500);
  mac.offline = true;
  await page.keyboard.press("ArrowRight");
  await expectCard(page, 2);
  await page.keyboard.press("ArrowLeft");
  await expectCard(page, 3);
  await expect(page.getByText("Not saved yet, retrying")).toBeVisible();
  expect(mac.vote(1)).toBeNull();

  // The first list after coming back still lacks these votes, and must not bring the photos back.
  mac.offline = false;
  await page.route("**/vote", (route) => route.abort());
  await page.reload();
  await expectCard(page, 3);
  await expect(page.getByText("2 of 6 sorted")).toBeVisible();
  await page.unroute("**/vote");
  await expect.poll(() => [mac.vote(1), mac.vote(2)]).toEqual(["album", "reject"]);
  await expect(page.getByText("Not saved yet, retrying")).toBeHidden();
});

test("turning a guessed photo offers to fix the next ones", async ({ page, mac }) => {
  mac.change(1, { unsure: true });
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  await page.keyboard.press("r");
  await page.getByRole("button", { name: "Also fix the next photos" }).click();
  await expect(page.getByText("Turned 2 more photos.")).toBeVisible();
  expect(mac.sent("media/1/rotate")).toEqual([{}, { following: 1 }]);
});

test("another person's choice shows only after making your own", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  mac.change(1, { votes: { 1: "reject" } });
  await page.goto("/trips/1/sort");
  await expectCard(page, 1);
  await expect(page.getByText("Sam: No")).toBeHidden();
  await page.keyboard.press("ArrowRight");
  await expectCard(page, 2);
  await page.getByRole("button", { name: /Filter/ }).click();
  await expect(page.getByRole("button", { name: /We disagree/ })).toBeHidden();
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: "Back to trip" }).click();
  await page.getByRole("link", { name: /Grid/ }).click();
  await page.getByRole("button", { name: "Photo P1.jpg, Album" }).click();
  await expect(page.getByRole("dialog").getByText("Sam: No")).toBeVisible();
});

test("the end says what to do next", async ({ page, mac }) => {
  mac.items.forEach((m) => mac.change(m.id, { votes: { 1: m.id === 1 ? "maybe" : "album" } }));
  await page.goto("/trips/1/sort");
  await expect(page.getByRole("heading", { name: "All sorted" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Compare the ones you weren't sure about (1)" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Finish the trip" })).toBeVisible();
});

test("the grid opens a photo where the choice can change", async ({ page, mac, isMobile }) => {
  await page.goto("/trips/1/grid");
  await page.getByRole("button", { name: "Photo P2.jpg, not sorted" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Album" }).click();
  await expect.poll(() => mac.vote(2)).toBe("album");
  await page.keyboard.press("ArrowRight");
  await expect(dialog.getByText("P3.jpg").last()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  // Safari doesn't focus a button that's tapped, so there's nothing to return to there.
  if (!isMobile) await expect(page.getByRole("button", { name: "Photo P2.jpg, Album" })).toBeFocused();
});
