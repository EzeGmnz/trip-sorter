import type { ArchiveDrive } from "../lib/api";
import { expect, test } from "./mac";

const drive = (changes: Partial<ArchiveDrive> = {}): ArchiveDrive => ({ id: "A", name: "Old photos", free: 1.2e12, why: "", folder: "Trip archive", left: { album: 2e8, originals: 9e9 }, too_big: 0, ...changes });

test.beforeEach(({ mac }) => {
  mac.trip.finished = true;
  mac.division.made = "";
  mac.change(1, { votes: { 1: "album" }, made: ["album", 1, null, ""] });
});

test("a trip goes to a drive once one is connected, and can be checked there", async ({ page, mac }) => {
  await page.goto("/trips/1/finish");
  await expect(page.getByText("Connect an external drive to the Mac.")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Archive on/ })).toHaveCount(0);

  // Nobody has to reload the page for it.
  mac.archives.drives = [drive(), drive({ id: "B", name: "Backups", why: "Time Machine uses it for backups" })];
  const start = page.getByRole("button", { name: "Archive on Old photos", exact: true });
  await expect(start).toBeEnabled();
  await expect(page.getByText("420 files, 9.0 GB. That fits on Old photos.")).toBeVisible();
  await expect(page.getByText("Time Machine uses it for backups.")).toBeVisible();
  await expect(page.getByRole("radio")).toHaveCount(1);
  await expect(page.getByText("It goes in Trip archive/Test trip on Old photos.")).toBeVisible();
  await expect(page.getByText("Neither are the 1 marked not sure and 2 still to sort.")).toBeVisible();

  await page.getByRole("button", { name: "Choose another folder" }).click();
  await expect(page.getByText("It goes in Trips/Test trip on Old photos.")).toBeVisible();
  await start.click();
  await expect(page.getByRole("heading", { name: "On Old photos" })).toBeVisible();
  await expect(page.getByText(/420 files, with the originals, archived today at .* The drive is connected\./)).toBeVisible();

  // It's done, so doing it again steps back.
  await expect(start).toBeHidden();
  await page.getByText("Archive again, or on another drive").click();
  await expect(start).toBeVisible();
  await expect(page.getByText("Everything is on Old photos.")).toBeVisible();

  await page.getByRole("button", { name: "Show the archive on Old photos in Finder" }).click();
  await page.getByRole("button", { name: "Check the archive on Old photos" }).click();
  await expect(page.getByText("1 file is missing or different.")).toBeVisible();
  expect(mac.sent("trips/1/archive")).toEqual([{ action: "folder" }, { action: "start", drive: "A", folder: "Trips", originals: true }, { action: "show", archive: 1 }, { action: "check", archive: 1 }]);
});

test("the size says if it fits, and only the album can go", async ({ page, mac }) => {
  mac.archives.drives = [drive({ free: 1e9, too_big: 2 })];
  await page.goto("/trips/1/finish");
  await expect(page.getByText("It doesn't fit: 9.0 GB has to be copied, and Old photos has 1.0 GB free.")).toBeVisible();
  await expect(page.getByText("2 files are too large for the format of Old photos")).toBeVisible();
  const start = page.getByRole("button", { name: "Archive on Old photos" });
  await expect(start).toBeDisabled();
  await page.getByRole("button", { name: "Album only" }).click();
  await expect(page.getByText("143 files, 200 MB. That fits on Old photos.")).toBeVisible();
  await start.click();
  await expect.poll(() => mac.sent("trips/1/archive")).toEqual([{ action: "start", drive: "A", folder: "Trip archive", originals: false }]);
});

test("an archive on a drive that's away still says where it is", async ({ page, mac }) => {
  mac.archives.archives = [
    { id: 4, drive: "A", name: "Old photos", folder: "Trip archive/Test trip", connected: false, whole: false, files: 12, originals: true, archived_at: "2024-03-01T10:20:00", checked_at: null, problems: [{ file: "P1.NEF", problem: "It isn't available here" }], damage: [], away: { files: 0, bytes: 0, lost: 0, without: [], needed: false } },
  ];
  await page.goto("/trips/1/finish");
  await expect(page.getByText("12 files, with the originals, archived 1 Mar 2024 at 10:20. The drive isn't connected now.")).toBeVisible();
  await expect(page.getByText("1 file couldn't be archived.")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Show the archive/ })).toHaveCount(0);
});

test("nothing can be archived before the folders are made, or on a server", async ({ page, mac }) => {
  mac.trip.finished = false;
  mac.archives.drives = [drive()];
  await page.goto("/trips/1/finish");
  const step = page.locator("section", { has: page.getByRole("heading", { name: "Archive on a drive" }) }).last();
  await expect(step.getByText("after the folders are made")).toBeVisible();
  await expect(step.getByRole("button")).toHaveCount(0);
  mac.trip.finished = true;
  mac.archives = { ...mac.archives, drives: [], cant: "This server can't archive on a drive yet." };
  await page.reload();
  await expect(step.getByText("This server can't archive on a drive yet.")).toBeVisible();
});

test("what's on the drive goes to the Trash after a check and three confirmations, and comes back", async ({ page, mac }) => {
  mac.archives.drives = [drive({ left: { album: 0, originals: 0 } })];
  mac.archives.on_camera = 3;
  mac.archives.archives = [{ id: 1, drive: "A", name: "Old photos", folder: "Trip archive/Test trip", connected: true, whole: true, files: 420, originals: true, archived_at: "2026-05-04T10:20:00", checked_at: null, problems: [], damage: [], away: { files: 0, bytes: 0, lost: 0, without: [], needed: false } }];
  await page.goto("/trips/1/finish");
  await page.getByText("Free up this Mac").click();
  await expect(page.getByText("3 files of this trip may still be on the camera or card.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Move to the Trash" })).toHaveCount(0);
  await page.getByRole("button", { name: "Check what can go" }).click();
  await expect(page.getByText("400 files (8.0 GB) are the same on Old photos, and can go to the Trash. 1 file stays here.")).toBeVisible();

  await page.getByRole("button", { name: "Move to the Trash" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toHaveAccessibleName("Move 400 files (8.0 GB) to the Trash?");
  await dialog.getByRole("button", { name: "Continue" }).click();
  await expect(dialog).toHaveAccessibleName("Old photos will have the only originals");
  await expect(dialog.getByText("Make a second backup first")).toBeVisible();
  await dialog.getByRole("button", { name: "Continue" }).click();
  const move = dialog.getByRole("button", { name: "Move 400 files" });
  await dialog.getByRole("textbox").fill("Test");
  await expect(move).toBeDisabled();
  await dialog.getByRole("textbox").fill("Test trip");
  await move.click();
  await expect(page.getByText("Moved 400 files to the Trash. Their space is only free once you empty it.")).toBeVisible();
  await expect(page.getByText("400 files are only on Old photos now.")).toBeVisible();
  await expect(page.getByText("Archive again, or on another drive")).toHaveCount(0);

  await page.getByRole("button", { name: "Bring back to this Mac" }).click();
  await expect(page.getByText("400 files are only on Old photos now.")).toHaveCount(0);
  expect(mac.sent("trips/1/archive").map((b) => (b as { action: string }).action)).toEqual(["remove", "confirm", "confirm", "confirm", "back"]);
});

test("photos that only a drive has can come from the card instead, and an edited file that's lost can be let go", async ({ page, mac }) => {
  mac.archives.drives = [drive({ left: { album: 0, originals: 0 } })];
  mac.archives.archives = [{ id: 1, drive: "A", name: "Old photos", folder: "Trip archive/Test trip", connected: true, whole: true, files: 420, originals: true, archived_at: "2026-05-04T10:20:00", checked_at: null, problems: [], damage: [], away: { files: 3, bytes: 8e6, lost: 1, without: [{ file: "P1.jpg", problem: "You edited it in Album", left: true }], needed: true } }];
  await page.goto("/trips/1/finish");
  await expect(page.getByRole("button", { name: "Bring back to this Mac" })).toBeVisible();
  await expect(page.getByRole("button", { name: /instead/ })).toHaveCount(0);
  await page.getByText("1 file you'd go on without").click();
  await expect(page.getByText("P1.jpg: You edited it in Album")).toBeVisible();
  await expect(page.getByText("To finish it again, bring them back first.")).toBeVisible();
  await page.getByRole("button", { name: "Go on without 1 file" }).click();
  await expect(page.getByRole("button", { name: /Go on without/ })).toHaveCount(0);
  await expect(page.getByText("you'd go on without")).toHaveCount(0);

  mac.archives.offered = { source: 1, label: "NIKON D5600" };
  // Also without the drive, because it may be the reason to ask for them.
  mac.archives.archives[0].connected = false;
  await page.reload();
  await expect(page.getByRole("button", { name: "Bring back to this Mac" })).toBeDisabled();
  await page.getByRole("button", { name: "Get them from NIKON D5600 instead" }).click();
  await expect(page.getByText("3 files are only on Old photos now.")).toHaveCount(0);
  expect(mac.sent("trips/1/archive")).toEqual([{ action: "without", archive: 1 }, { action: "instead" }]);
});

test("nothing waits for a note that only a lost drive has, and it's listed by name", async ({ page, mac }) => {
  mac.archives.archives = [{ id: 1, drive: "A", name: "Old photos", folder: "Trip archive/Test trip", connected: false, whole: true, files: 420, originals: true, archived_at: "2026-05-04T10:20:00", checked_at: null, problems: [], damage: [], away: { files: 1, bytes: 2e3, lost: 1, without: [{ file: "P1.xmp", problem: "It stood next to a photo that's here", left: true }], needed: false } }];
  await page.goto("/trips/1/finish");
  await expect(page.getByText("The trip can be finished without it.")).toBeVisible();
  await page.getByText("1 file you'd go on without").click();
  await expect(page.getByText("P1.xmp: It stood next to a photo that's here")).toBeVisible();
  await expect(page.getByRole("button", { name: "Go on without 1 file" })).toBeEnabled();
});

test("files that the app doesn't know are named, and never pass for archived", async ({ page, mac }) => {
  mac.archives.drives = [drive({ left: { album: 0, originals: 0 } })];
  mac.archives.others = [{ file: "Album/P1-Edit.psd", problem: "The app didn't import or make it, so it isn't copied to the drive", left: true }];
  mac.archives.archives = [{ id: 1, drive: "A", name: "Old photos", folder: "Trip archive/Test trip", connected: true, whole: true, files: 420, originals: true, archived_at: "2026-05-04T10:20:00", checked_at: null, problems: [], damage: [], away: { files: 0, bytes: 0, lost: 0, without: [], needed: false } }];
  await page.goto("/trips/1/finish");
  await page.getByText("Not on the drive: 1 file").click();
  await expect(page.getByText("Album/P1-Edit.psd")).toBeVisible();
  await expect(page.getByText(/Everything is on/)).toHaveCount(0);
});

test("originals in linked folders only go when they're included, and their folders are named", async ({ page, mac }) => {
  mac.archives.drives = [drive({ left: { album: 0, originals: 0 } })];
  mac.archives.archives = [{ id: 1, drive: "A", name: "Old photos", folder: "Trip archive/Test trip", connected: true, whole: true, files: 420, originals: true, archived_at: "2026-05-04T10:20:00", checked_at: null, problems: [], damage: [], away: { files: 0, bytes: 0, lost: 0, without: [], needed: false } }];
  await page.goto("/trips/1/finish");
  await page.getByText("Free up this Mac").click();
  const include = page.getByRole("checkbox", { name: "Include originals in linked folders" });
  await expect(page.getByRole("button", { name: "Check what can go" })).toBeVisible();
  // A trip that isn't linked to a folder has nothing to choose.
  await expect(include).toHaveCount(0);
  mac.sources.push({ id: 2, kind: "folder", label: "Trip", managed: false, count: 12, problems: [] });
  await page.reload();
  await page.getByText("Free up this Mac").click();
  await expect(include).not.toBeChecked();
  await page.getByRole("button", { name: "Check what can go" }).click();
  await expect(page.getByRole("button", { name: "Move to the Trash" })).toBeVisible();
  await expect(page.getByText("/Users/test/Pictures/Trip")).toHaveCount(0);
  // What was checked says nothing about them.
  await include.check();
  await expect(page.getByRole("button", { name: "Move to the Trash" })).toHaveCount(0);
  await page.getByRole("button", { name: "Check what can go" }).click();
  await expect(page.getByText("12 files (300 MB) in /Users/test/Pictures/Trip")).toBeVisible();
  await page.getByRole("button", { name: "Move to the Trash" }).click();
  await expect(page.getByRole("dialog").getByText("This folder is in iCloud Drive, so they go from there and your other devices too.")).toBeVisible();
  expect(mac.sent("trips/1/archive")).toEqual([
    { action: "remove", archive: 1, linked: false },
    { action: "remove", archive: 1, linked: true },
  ]);
});

test("a check from before never leads to the Trash, and an archive of only the album doesn't either", async ({ page, mac }) => {
  mac.archives.drives = [drive()];
  const kept = { id: 1, drive: "A", name: "Old photos", folder: "Trip archive/Test trip", connected: true, whole: true, files: 143, originals: false, archived_at: "2026-05-04T10:20:00", checked_at: null, problems: [], damage: [], away: { files: 0, bytes: 0, lost: 0, without: [], needed: false } };
  mac.archives.archives = [kept];
  mac.job("remove-check", { files: 400, bytes: 8e9, token: "t0", problems: [] });
  await page.goto("/trips/1/finish");
  await expect(page.getByRole("heading", { name: "On Old photos" })).toBeVisible();
  await expect(page.getByText("Free up this Mac")).toHaveCount(0);
  kept.originals = true;
  await page.reload();
  await page.getByText("Free up this Mac").click();
  await expect(page.getByRole("button", { name: "Check what can go" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Move to the Trash" })).toHaveCount(0);
  // Something changed, so the drive doesn't have the trip as it is now.
  mac.change(1, { o: 6 });
  await page.reload();
  await expect(page.getByText("finish again first if the changes have to be on the drive too")).toBeVisible();
  await expect(page.getByText("Free up this Mac")).toHaveCount(0);
});
