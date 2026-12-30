import { expect, test } from "./mac";

test.beforeEach(({ mac }) => {
  (["share", "album", "reject", "maybe"] as const).forEach((choice, i) => mac.change(i + 1, { votes: { 1: choice } }));
});

test("finishing shows the plan, the result, and can be undone", async ({ page, mac }) => {
  await page.goto("/trips/1/finish");
  await expect(page.getByText("2 still to sort and 1 marked not sure.")).toBeVisible();
  await page.getByRole("button", { name: "Finish trip" }).click();
  await expect(page.getByRole("heading", { name: "The folders are made" })).toBeVisible();
  await expect(page.getByText("2 items in Album, 1 to share, 1 reject moved.")).toBeVisible();
  await expect(page.getByText("/Trips/Test trip")).toBeVisible();
  await expect(page.getByText("1 item may have a face cut off")).toBeVisible();
  await expect(page.getByText("1 item was already in Google Photos")).toBeVisible();

  // Nothing has to be done about it anymore, so what could be is folded away.
  await expect(page.getByRole("button", { name: "Undo finish" })).toBeHidden();
  await page.getByText("Change or undo").click();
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
  expect(mac.sent("trips/1/trash")).toEqual([{ confirm: true, count: 2 }]);
});

test("the camera stays locked until the album is confirmed", async ({ page, mac }) => {
  await page.goto("/trips/1/finish");
  await expect(page.getByText("Available after the album is confirmed in Google Photos. Google keeps JPEGs only, so this Mac will have the only original RAW files.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Check the camera or card" })).toBeDisabled();
  await expect(page.getByRole("button", { name: /Delete/ })).toHaveCount(0);
  expect(mac.requests).toEqual([]);
});

test("freeing the camera takes a check and three separate confirmations", async ({ page, mac }) => {
  mac.space.album_verified = true;
  await page.goto("/trips/1/finish");
  await page.getByRole("button", { name: "Check the camera or card" }).click();
  await expect(page.getByText("5 files (2.5 GB) match this Mac's copy exactly and can be deleted.")).toBeVisible();
  await expect(page.getByText("1 photo didn't match or couldn't be found")).toBeVisible();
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
  await expect(dialog.getByRole("heading")).toHaveText("Delete 5 files (2.5 GB) from the camera or card?");
  await dialog.getByRole("button", { name: "Continue" }).dblclick();
  await expect(dialog.getByRole("heading")).toHaveText("These files can't be recovered from the camera");
  await expect(dialog.getByText("The originals stay on this Mac.")).toBeVisible();
  await expect(cancel).toBeFocused();
  expect(answers()).toHaveLength(1);

  await dialog.getByRole("button", { name: "Continue" }).click();
  await expect(cancel).toBeFocused();
  const last = dialog.getByRole("button", { name: "Delete 5 files" });
  await dialog.getByRole("textbox").fill("test trip");
  await page.waitForTimeout(1000);
  await expect(last).toBeDisabled();
  await dialog.getByRole("textbox").fill("Test trip");
  await page.keyboard.press("Enter");
  expect(answers()).toHaveLength(2);
  await last.click();
  await expect(page.getByText("Deleted 5 files from the camera or card.")).toBeVisible();
  expect(answers()).toEqual([
    { ids: [1, 2, 3], token: "t0", answer: "yes" },
    { ids: [1, 2, 3], token: "t1", answer: "yes" },
    { ids: [1, 2, 3], token: "t2", answer: "Test trip" },
  ]);
});

test("a card that was formatted isn't asked for forever", async ({ page, mac }) => {
  Object.assign(mac.space, { album_verified: true, card_hidden: ["DSC_0001.NEF"] });
  await page.goto("/trips/1/finish");
  const asked = page.getByText("DSC_0001.NEF may still be on the card with a hidden name");
  await expect(asked).toBeVisible();
  await page.getByRole("button", { name: "The card was formatted" }).click();
  await expect(asked).toBeHidden();
  await expect(page.getByRole("button", { name: "The card was formatted" })).toHaveCount(0);
  expect(mac.sent("trips/1/cleanup")).toEqual([{ formatted: true }]);
});

test("the camera says why it's locked although the album is confirmed", async ({ page, mac }) => {
  const why = "P2.jpg is chosen for the album but not in Google Photos yet. Finish again and upload the album, then the camera can be freed.";
  Object.assign(mac.space, { album_verified: true, locked: why });
  await page.goto("/trips/1/finish");
  await expect(page.getByRole("status").filter({ hasText: why })).toBeVisible();
  await expect(page.getByRole("button", { name: "Check the camera or card" })).toBeDisabled();

  // Files that came later stay behind, and the others can go.
  Object.assign(mac.space, { locked: "", later: 2 });
  await page.reload();
  await expect(page.getByText("2 files were added after the trip was finished. They stay on the camera until you finish again and upload the album.")).toBeVisible();
  await page.getByRole("button", { name: "Check the camera or card" }).click();
  await page.getByRole("button", { name: "Delete from camera or card" }).click();

  // Someone chooses one on a phone meanwhile, so the next step says why it stops here.
  mac.space.locked = why;
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Continue" }).click();
  await expect(dialog.getByRole("alert").filter({ hasText: /./ })).toHaveText(why);
  await expect(dialog.getByText("Step 1 of 3")).toBeVisible();
});

test("freeing the camera says when Google only has copies with other colors", async ({ page, mac }) => {
  mac.space.album_verified = true;
  mac.trip.finished = true;
  mac.change(1, { made: ["share", 1, null, "k1:100"] });
  mac.change(2, { made: ["album", 1, null, ""] });
  // Not in the album, so it isn't in Google either.
  mac.change(3, { made: ["reject", 1, null, "k1:100"] });
  await page.goto("/trips/1/finish");
  const said = "1 copy has a look, so Google Photos has it with changed colors. Its original is only on this Mac.";
  await expect(page.getByText(said)).toBeVisible();
  await page.getByRole("button", { name: "Check the camera or card" }).click();
  await page.getByRole("button", { name: "Delete from camera or card" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Continue" }).click();
  await expect(dialog.getByText("Step 2 of 3")).toBeVisible();
  await expect(dialog.getByText(said)).toBeVisible();
  mac.change(1, { made: ["share", 1, null, ""] });
  await page.reload();
  await expect(page.getByRole("button", { name: "Check the camera or card" })).toBeEnabled();
  await expect(page.getByText("has a look")).toBeHidden();
});

test("a trip that has its folder together with another one says so", async ({ page, mac }) => {
  mac.sharesFolder = ["JOURNEY"];
  await page.goto("/trips/1/finish");
  await expect(page.getByRole("status").filter({ hasText: "This trip and JOURNEY have the same folder on this Mac." })).toBeVisible();
});

test("what the app found while nobody was looking stays until the owner presses OK", async ({ page, mac }) => {
  const gone = "Its original isn't in /Volumes/Trip now, so the copies the app made of it stay";
  mac.notices = [1, 2, 3, 4, 5].map((n) => ({ id: 7, file: `P${n}.jpg`, problem: gone }));
  mac.notices.push({ id: 8, file: "P6.NEF", problem: "Moving it to the Trash was interrupted, so it's back where it was" });
  for (const where of ["", "/finish"]) {
    await page.goto(`/trips/1${where}`);
    await expect(page.getByText(`P1.jpg, P2.jpg, P3.jpg and 2 more: ${gone}.`)).toBeVisible();
    await expect(page.getByText("P6.NEF: Moving it to the Trash was interrupted, so it's back where it was.")).toBeVisible();
  }
  await page.getByRole("button", { name: "OK" }).click();
  await expect(page.getByText("P6.NEF")).toBeHidden();
  expect(mac.sent("trips/1/notices")).toEqual([{ seen: [7, 8] }]);
});

test("only the owner can finish", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  await page.goto("/trips/1");
  await expect(page.getByRole("link", { name: /Grid/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Finish|Add photos/ })).toHaveCount(0);
});

test("rejects in the Trash stay on the camera, and the page says so before and after", async ({ page, mac }) => {
  Object.assign(mac.space, { album_verified: true, rejects_there: 2 });
  mac.trip.finished = true;
  await page.goto("/trips/1/finish");
  await page.getByRole("button", { name: "Move rejects to Trash" }).click();
  await expect(page.getByRole("dialog").getByText("2 of these are still on the camera or card and will stay there")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
  Object.assign(mac.space, { rejects_there: 0, only_there: 2 });
  await page.reload();
  await expect(page.getByText("2 rejects went to the Trash, so this Mac may have no copy of them anymore. They stay on the camera.")).toBeVisible();
});

test("Google Photos: set up once, sign in, upload and confirm", async ({ page, mac }) => {
  await page.goto("/trips/1/finish");
  await expect(page.getByRole("button", { name: "Finish trip" })).toBeVisible();
  // The step is there to see, with nothing to press before there are folders.
  await expect(page.getByRole("heading", { name: "Upload to Google Photos" })).toBeVisible();
  await expect(page.getByText("Once the folders are made.")).toBeVisible();
  await expect(page.getByRole("button", { name: /Upload|Sign in|Choose the/ })).toHaveCount(0);
  mac.trip.finished = true;
  await page.reload();
  await expect(page.getByText("Trip Sorter can only see albums it made itself")).toBeVisible();
  await expect(page.getByRole("link", { name: "Photos Library API" })).toHaveAttribute("href", "https://console.cloud.google.com/apis/library/photoslibrary.googleapis.com");
  await page.getByRole("button", { name: "Choose the downloaded file" }).click();
  await page.getByRole("button", { name: "Sign in to Google" }).click();
  await expect(page.getByRole("button", { name: "Waiting for Google" })).toBeDisabled();
  mac.google = { configured: true, connected: true, account: "sam@example.com" };
  await expect(page.getByText("Signed in as sam@example.com")).toBeVisible();
  await expect(page.getByText("143 files, 200 MB.")).toBeVisible();
  await page.getByRole("button", { name: "Upload album" }).click();
  await expect(page.getByText("You can leave this page")).toBeVisible();
  await expect(page.getByText("Album confirmed in Google Photos: 143 of 143 files")).toBeVisible();
  await expect(page.getByRole("link", { name: "Open the album" })).toHaveAttribute("href", "https://photos.google.com/album/1");
  await expect(page.getByRole("button", { name: "Upload again" })).toBeHidden();
  // Confirming the album is what unlocks the camera.
  await expect(page.getByRole("button", { name: "Check the camera or card" })).toBeEnabled();
  expect(mac.sent("google")).toEqual([{ action: "setup" }, { action: "connect" }]);

  // Nothing changed, so it's folded away.
  await page.getByText("Change or undo").click();
  await page.getByRole("button", { name: "Finish again" }).click();
  await expect(page.getByText("The album folder changed since the last upload")).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload again" })).toBeEnabled();
  await page.getByRole("button", { name: "Disconnect" }).click();
  await expect(page.getByRole("button", { name: "Sign in to Google" })).toBeVisible();
});

test("Google Photos: an upload with problems isn't confirmed", async ({ page, mac }) => {
  mac.trip.finished = true;
  mac.google = { configured: true, connected: true, account: "" };
  mac.uploadResult = { ...mac.uploadResult, uploaded: 141, already: 0, removed: 2, problems: [{ file: "P1.jpg", problem: "Google refused it" }] };
  await page.goto("/trips/1/finish");
  await page.getByRole("button", { name: "Upload album" }).click();
  await expect(page.getByText("141 of 143 files are in Google Photos.")).toBeVisible();
  await expect(page.getByText("2 files no longer in the album were taken out of it.")).toBeVisible();
  await page.getByText("1 file had a problem").click();
  await expect(page.getByText("Google refused it")).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload again" })).toBeEnabled();
  await expect(page.getByRole("button", { name: "Check the camera or card" })).toBeDisabled();
});

test("says when the folders no longer match the choices", async ({ page, mac }) => {
  await page.goto("/trips/1/finish");
  await page.getByRole("button", { name: "Finish trip" }).click();
  await expect(page.getByRole("heading", { name: "The folders are made" })).toBeVisible();
  await expect(page.getByText("The folders are out of date.")).toBeHidden();
  await page.goto("/trips/1/grid?photo=2");
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "No", exact: true }).click();
  await page.keyboard.press("ArrowLeft");
  await dialog.getByRole("button", { name: "Turn photo right" }).click();
  await expect.poll(() => mac.items[0].o).toBe(6);
  await page.goto("/trips/1");
  await page.getByRole("link", { name: "Finish 2 changes not in the folders" }).click();
  await expect(page.getByText("The folders are out of date. 2 items changed since you finished.")).toBeVisible();
  await page.getByRole("button", { name: "Finish again" }).click();
  await expect(page.getByText("The folders are out of date.")).toBeHidden();
});

test("the album can be divided by part or by day", async ({ page, mac }) => {
  await page.goto("/trips/1/finish");
  const ways = page.getByRole("group", { name: "Divide the album" });
  const folders = page.getByRole("list", { name: "Folders in Album" });
  await expect(ways.getByRole("button", { name: "Not divided" })).toHaveAttribute("aria-pressed", "true");
  await expect(folders).toBeHidden();
  await ways.getByRole("button", { name: "By part" }).click();
  await expect(page.getByRole("link", { name: "Name the parts" })).toHaveAttribute("href", "/trips/1/parts");
  await ways.getByRole("button", { name: "By day" }).click();
  await expect(folders.getByRole("listitem")).toHaveText(["01 Friday 1 May1", "02 Saturday 2 May1"]);
  await page.getByRole("button", { name: "Finish trip" }).click();
  await expect(page.getByRole("heading", { name: "The folders are made" })).toBeVisible();
  expect(mac.sent("trips/1/finish")).toEqual([{ by: "days" }]);

  // It's remembered, and changing it takes another finish. Until then it's folded away.
  await page.reload();
  await expect(ways).toBeHidden();
  await page.getByText("Change or undo").click();
  await expect(ways.getByRole("button", { name: "By day" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Finish again to divide the album this way")).toBeHidden();
  await ways.getByRole("button", { name: "Not divided" }).click();
  await expect(page.getByText("Finish again to divide the album this way.")).toBeVisible();
  await page.getByRole("button", { name: "Finish again" }).click();
  await expect(page.getByText("Finish again to divide the album this way.")).toBeHidden();
  expect(mac.sent("trips/1/finish").at(-1)).toEqual({ by: "" });
});

test("shows which photos to add to the album yourself, because Google Photos had them before", async ({ page, mac }) => {
  const mine = page.getByText("1 item to add to the album yourself");
  mac.google = { configured: true, connected: true, account: "" };
  mac.sources.push({ id: 9, kind: "google", label: "Chosen", managed: true, count: 2, problems: [] });
  // Only what's in the album alone: a share has a copy, and so it's uploaded.
  mac.change(1, { source: 9 });
  mac.change(2, { source: 9 });
  await page.goto("/trips/1/finish");
  await expect(page.getByText("1 more item is already in Google Photos, so it isn't copied. After uploading, you see here how to add it to the album.")).toBeVisible();
  await page.getByRole("button", { name: "Finish trip" }).click();
  await expect(page.getByRole("button", { name: "Upload album" })).toBeVisible();
  // There's no album yet to add it to.
  await expect(mine).toBeHidden();
  await page.getByRole("button", { name: "Upload album" }).click();
  await mine.click();
  await expect(page.getByText("It was in your Google Photos library before, so it wasn't uploaded again.")).toBeVisible();
  const picture = page.getByRole("img", { name: "P2.jpg" });
  await picture.scrollIntoViewIfNeeded();
  await expect(picture).toBeInViewport();
  // In its place in the list, and not over the page.
  const box = (await picture.boundingBox())!;
  expect([box.width === box.height, box.width > 80 && box.width < 180]).toEqual([true, true]);
  await expect(page.getByRole("img", { name: "P1.jpg" }).and(page.locator("details img"))).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Open the album" })).toBeVisible();
});

test("says when photos changed part since the folders were made", async ({ page, mac }) => {
  mac.trip.finished = true;
  mac.google = { configured: true, connected: true, account: "" };
  mac.space.titles = 8;
  const parts = Array.from({ length: 8 }, (_, i) => ({ folder: `0${i + 1} Part ${i + 1}`, count: 2 }));
  mac.division = { ...mac.division, by: "parts", made: "parts", changed: 3, parts };
  await page.goto("/trips/1/finish");
  await expect(page.getByText("The parts changed. Finish again to put 3 items in the right folder.")).toBeVisible();
  await expect(page.getByRole("list", { name: "Folders in Album" }).getByRole("listitem").last()).toHaveText("2 more folders4");
  await expect(page.getByText("a title picture before each of the 8 sections")).toBeVisible();
  await page.getByRole("button", { name: "Finish again" }).click();
  await expect(page.getByText("The parts changed.")).toBeHidden();
});

test("a task that's running shows how far it is", async ({ page, mac }) => {
  mac.jobs = [{ id: 1, kind: "finish", state: "running", done: 3, total: 6, message: "", error: "", result: {} }];
  await page.goto("/trips/1/finish");
  const bar = page.getByRole("progressbar").first();
  await expect(bar).toBeVisible();
  expect((await bar.boundingBox())!.width).toBeGreaterThan(100);
});

test("a video that Google is still processing can be checked again without uploading", async ({ page, mac }) => {
  Object.assign(mac.trip, { finished: true });
  Object.assign(mac.google, { configured: true, connected: true });
  mac.uploadResult = { ...mac.uploadResult, processing: 1 };
  await page.goto("/trips/1/finish");
  await page.getByRole("button", { name: "Upload album" }).click();
  await expect(page.getByText("Everything is uploaded, but Google is still processing 1 video.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Check the camera or card" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Upload again" })).toBeHidden();
  mac.uploadResult = { ...mac.uploadResult, processing: 0 };
  await page.getByRole("button", { name: "Check again" }).click();
  await expect(page.getByText("Album confirmed in Google Photos")).toBeVisible();
  expect(mac.sent("trips/1/upload")).toEqual([{}, { check: true }]);
});

test("what an earlier version left next to deleted RAWs can still be looked for", async ({ page, mac }) => {
  Object.assign(mac.space, { album_verified: true, removable: 0, leftovers: 2 });
  await page.goto("/trips/1/finish");
  await expect(page.getByText("An earlier version of the app deleted 2 RAWs from the card without their JPEGs or sidecars.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Check the camera or card" })).toBeEnabled();
});

test("rejected originals are listed on their own and only go after a yes of their own", async ({ page, mac }) => {
  mac.trip.finished = true;
  mac.space.linked_rejects = {
    places: [
      { folder: "/Users/sam/Pictures/Lisbon", synced: "", files: 4, size: 5e7 },
      { folder: "/Users/sam/Dropbox/Lisbon", synced: "Dropbox", files: 1, size: 2e7 },
    ],
    stay: [{ why: "isn't on this Mac's own disk", count: 2 }],
    count: 3,
    size: 7e7,
    token: "seen",
  };
  await page.goto("/trips/1/finish");
  await expect(page.getByText("3 rejects are originals, not copies.")).toBeVisible();
  await expect(page.getByText("2 rejected originals stay where they are, because each isn't on this Mac's own disk.")).toBeVisible();
  await page.getByRole("button", { name: "Move originals to Trash" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading")).toHaveText("Move 3 originals to the Trash?");
  await expect(dialog.getByText("These are the originals, not copies.")).toBeVisible();
  await expect(dialog.getByText("This folder is in Dropbox, so it goes from there and your other devices too.")).toBeVisible();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  expect(mac.sent("trips/1/trash")).toEqual([]);
  // What changes while the question is open isn't part of the answer.
  await page.getByRole("button", { name: "Move originals to Trash" }).click();
  mac.space.linked_rejects = { ...mac.space.linked_rejects, token: "newer" };
  await dialog.getByRole("button", { name: "Move originals to Trash" }).click();
  await expect(page.getByText("Moved 3 items to the Trash.")).toBeVisible();
  expect(mac.sent("trips/1/trash")).toEqual([{ confirm: true, linked: "seen" }]);
});

test("a finish that stopped halfway doesn't look done", async ({ page, mac, isMobile }) => {
  mac.trip.finished = true;
  mac.jobs = [{ id: 1, kind: "finish", state: "failed", done: 3, total: 6, message: "", error: "There isn't enough space on this Mac.", result: {} }];
  await page.goto("/trips/1/finish");
  await expect(page.getByRole("alert").filter({ hasText: "There isn't enough space" })).toBeVisible();
  const step = page.locator("section").filter({ has: page.getByRole("heading", { name: /folders/ }) });
  await expect(step.getByRole("heading", { name: "Update the folders" })).toBeVisible();
  await expect(step.getByText("Done", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Show in Finder" })).toHaveCount(isMobile ? 0 : 1);
  await page.getByRole("button", { name: "Finish again" }).click();
  await expect(step.getByText("Done", { exact: true })).toHaveCount(1);
  if (isMobile) return;
  await page.getByRole("button", { name: "Show in Finder" }).click();
  await expect.poll(() => mac.sent("trips/1/folder").length).toBe(1);
});

test("a finish without its originals names each of them", async ({ page, mac }) => {
  const problems = ["a.NEF", "b.NEF"].map((file) => ({ file, problem: "It isn't in Originals now" }));
  mac.jobs = [{ id: 1, kind: "finish", state: "failed", done: 0, total: 0, message: "", error: "2 originals aren't available.", result: { problems } }];
  await page.goto("/trips/1/finish");
  await expect(page.getByRole("alert").filter({ hasText: "2 originals aren't available." })).toBeVisible();
  await page.getByText("2 files had a problem").click();
  await expect(page.getByRole("listitem").filter({ hasText: "b.NEF: It isn't in Originals now" }).last()).toBeVisible();
});

test("once nothing is left on the camera, the page doesn't say where originals must be", async ({ page, mac }) => {
  Object.assign(mac.trip, { finished: true, album_verified: true });
  Object.assign(mac.space, { album_verified: true, removable: 0 });
  await page.goto("/trips/1/finish");
  await expect(page.getByText("Nothing from this trip is left to delete on the camera or card.")).toBeVisible();
  await expect(page.getByText(/only original RAW files/)).toHaveCount(0);
  await expect(page.getByText(/originals stay on this Mac/)).toHaveCount(0);
});

test("someone on their own isn't asked how to review together", async ({ page, mac }) => {
  await page.goto("/trips/1");
  await expect(page.getByRole("heading", { name: "How you review" })).toBeVisible();
  mac.people = [mac.me];
  await page.reload();
  await expect(page.getByRole("heading", { name: "Around this trip" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "How you review" })).toHaveCount(0);
});
