import { expect, test } from "./mac";

test.beforeEach(({ mac }) => {
  mac.trip.finished = true;
  mac.change(1, { votes: { 1: "album" }, made: ["album", 1, null, ""] });
  mac.sources = [{ id: 2, kind: "drive", label: "Lisbon", managed: true, count: 6, problems: [] }];
});

test("a trip from Google Drive can have its folder tidied, and that can be taken back", async ({ page, mac }) => {
  await page.goto("/trips/1/finish");
  await expect(page.getByText("This trip came from Lisbon in Google Drive.")).toBeVisible();
  await page.getByRole("button", { name: "Sign in to Google" }).last().click();
  await expect(page.getByText("Signed in as sam@example.com").last()).toBeVisible();

  await page.getByRole("button", { name: "See what can go" }).click();
  await expect(page.getByText("2 photos can go to Drive's trash: 3 files, 24 MB.")).toBeVisible();
  await page.getByText("Show the 3 files").click();
  await expect(page.getByText("P2.xmp")).toBeVisible();
  // Nothing moves before a yes.
  await page.getByRole("button", { name: "Move to Drive's trash" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("After that Google deletes them for good.")).toBeVisible();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  expect(mac.sent("trips/1/drive").map((b) => b.action)).toEqual(["connect", "check"]);
  await page.getByRole("button", { name: "Move to Drive's trash" }).click();
  await dialog.getByRole("button", { name: "Move to Drive's trash" }).click();
  await expect(page.getByText(/2 rejected photos are in Drive's trash, moved today/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Move to Drive's trash" })).toBeHidden();
  expect(mac.sent("trips/1/drive").at(-1)).toEqual({ action: "trash", token: "exactly these" });

  await page.getByRole("button", { name: "Put them back" }).click();
  await expect(page.getByText("3 files are back in the folder.")).toBeVisible();
  await expect(page.getByRole("button", { name: "See what can go" })).toBeVisible();
});

test("the finished photos go in, and the page says what stays and who else loses something", async ({ page, mac }) => {
  Object.assign(mac.tidy, { connected: true, account: "sam@example.com", open: 1 });
  mac.tidy.folders[0].gone = 1;
  mac.canGo = { ...mac.canGo, shared: 2, last: 1, problems: [{ file: "P3.jpg", problem: "P3.jpg was changed in Google Drive since it was imported", left: true }] };
  await page.goto("/trips/1/finish");
  await page.getByRole("button", { name: "Look what became of it" }).click();
  await expect(page.getByText("on the way to Drive's trash")).toBeHidden();

  await page.getByRole("button", { name: "Add the finished photos" }).click();
  await expect(page.getByText("3 finished files are in Test trip there.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Open them" })).toHaveAttribute("href", "https://drive.google.com/drive/folders/1made");

  await page.getByRole("button", { name: "Include it" }).click();
  await expect(page.getByText("2 of the files are shared, so they disappear for other people too.")).toBeVisible();
  await expect(page.getByText("1 of the photos isn't on this Mac anymore")).toBeVisible();
  await page.getByText("1 file stays there").click();
  await expect(page.getByText("was changed in Google Drive since it was imported")).toBeVisible();
  expect(mac.sent("trips/1/drive")).toEqual([{ action: "settle" }, { action: "add", folder: 2 }, { action: "check", folder: 2, gone: true }]);
});

test("a trip from somewhere else, or a sign-in that was cancelled", async ({ page, mac }) => {
  await page.goto("/trips/1/finish?drive=cancelled");
  await expect(page.getByText("The sign-in was cancelled, so nothing changed.")).toBeVisible();
  await expect(page).toHaveURL(/finish$/);
  // It comes back to where it was pressed, below a long page.
  await expect(page.getByRole("heading", { name: "Tidy Google Drive" })).toBeInViewport();
  mac.sources = [{ id: 1, kind: "card", label: "Card", managed: true, count: 6, problems: [] }];
  await page.reload();
  await expect(page.getByRole("heading", { name: "Archive on a drive" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Tidy Google Drive" })).toBeHidden();
});
