import { expect, test } from "./mac";

test.beforeEach(({ mac }) => {
  (["share", "album", "reject", "maybe"] as const).forEach((choice, i) => mac.change(i + 1, { votes: { 1: choice } }));
});

test("finishing shows the plan, the result, and can be undone", async ({ page, mac }) => {
  await page.goto("/trips/1/finish");
  await expect(page.getByText("2 still to sort and 1 marked not sure.")).toBeVisible();
  await page.getByRole("button", { name: "Finish trip" }).click();
  await expect(page.getByRole("heading", { name: "The trip is finished" })).toBeVisible();
  await expect(page.getByText("2 items in Album, 1 to share, 1 reject moved.")).toBeVisible();
  await expect(page.getByText("/Trips/Test trip")).toBeVisible();
  await expect(page.getByText("1 photo may have the subject cut off")).toBeVisible();
  await expect(page.getByText("1 item was already in Google Photos")).toBeVisible();

  await page.getByRole("button", { name: "Finish again" }).click();
  await expect.poll(() => mac.sent("trips/1/finish").length).toBe(2);
  await expect(page.getByRole("button", { name: "Undo finish" })).toBeEnabled();
  await page.getByRole("button", { name: "Undo finish" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();
  await dialog.getByRole("button", { name: "Undo finish" }).click();
  await expect(page.getByRole("button", { name: "Finish trip" })).toBeVisible();
  await expect(page.getByText("/Trips/Test trip/Album/P1.jpg")).toBeVisible();
  expect(mac.requests.map((r) => r.path)).toEqual(["trips/1/finish", "trips/1/finish", "trips/1/undo"]);
});

test("rejects go to the Trash only after confirming the count and size", async ({ page, mac }) => {
  await page.goto("/trips/1/finish");
  await page.getByRole("button", { name: "Move rejects to Trash" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("2 items (1.5 GB)");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  expect(mac.requests).toEqual([]);
  await page.getByRole("button", { name: "Move rejects to Trash" }).click();
  await dialog.getByRole("button", { name: "Move to Trash" }).click();
  await expect(page.getByText("Moved 2 items to the Trash.")).toBeVisible();
  expect(mac.sent("trips/1/trash")).toEqual([{ confirm: true }]);
});

test("the camera stays locked until the album is confirmed", async ({ page, mac }) => {
  await page.goto("/trips/1/finish");
  await expect(page.getByText("Available after the album is confirmed in Google Photos. Google keeps JPEGs only, so your original RAW files must stay on this Mac.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Check the camera or card" })).toBeDisabled();
  await expect(page.getByRole("button", { name: /Delete/ })).toHaveCount(0);
  expect(mac.requests).toEqual([]);
});

test("freeing the camera takes a check and three separate confirmations", async ({ page, mac }) => {
  mac.space.album_verified = true;
  await page.goto("/trips/1/finish");
  await page.getByRole("button", { name: "Check the camera or card" }).click();
  await expect(page.getByText("3 files (2.5 GB) match this Mac's copy exactly and can be deleted.")).toBeVisible();
  await expect(page.getByText("1 file didn't match or couldn't be found")).toBeVisible();
  const dialog = page.getByRole("dialog");
  const cancel = dialog.getByRole("button", { name: "Cancel" });
  const answers = () => mac.sent("trips/1/cleanup").slice(1);

  // Enter lands on Cancel, so it can't walk through the steps.
  await page.getByRole("button", { name: "Delete from camera or card" }).click();
  await expect(cancel).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(dialog).toBeHidden();
  expect(answers()).toEqual([]);

  await page.getByRole("button", { name: "Delete from camera or card" }).click();
  await expect(dialog.getByRole("heading")).toHaveText("Delete 3 files (2.5 GB) from the camera or card?");
  await dialog.getByRole("button", { name: "Continue" }).dblclick();
  await expect(dialog.getByRole("heading")).toHaveText("These files can't be recovered from the camera. The originals stay on this Mac.");
  await expect(cancel).toBeFocused();
  expect(answers()).toHaveLength(1);

  await dialog.getByRole("button", { name: "Continue" }).click();
  await expect(cancel).toBeFocused();
  const last = dialog.getByRole("button", { name: "Delete 3 files" });
  await dialog.getByRole("textbox").fill("test trip");
  await page.waitForTimeout(1000);
  await expect(last).toBeDisabled();
  await dialog.getByRole("textbox").fill("Test trip");
  await page.keyboard.press("Enter");
  expect(answers()).toHaveLength(2);
  await last.click();
  await expect(page.getByText("Deleted 3 files from the camera or card.")).toBeVisible();
  expect(answers()).toEqual([
    { ids: [1, 2, 3], token: "t0", answer: "yes" },
    { ids: [1, 2, 3], token: "t1", answer: "yes" },
    { ids: [1, 2, 3], token: "t2", answer: "Test trip" },
  ]);
});

test("only the owner can finish", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  await page.goto("/trips/1");
  await expect(page.getByRole("link", { name: /Grid/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Finish|Add photos/ })).toHaveCount(0);
});
