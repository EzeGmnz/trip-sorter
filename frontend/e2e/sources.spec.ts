import { expect, test } from "./mac";

const add = (page: import("@playwright/test").Page) => page.goto("/trips/1/add");

test("Dropbox comes straight back with its folders open", async ({ page, mac }) => {
  await add(page);
  await page.getByRole("button", { name: /In Dropbox/ }).click();
  // The second tap is on Dropbox's own page. It comes back with the folders open.
  await page.getByRole("button", { name: "Trips" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Folders inside are imported too")).toBeVisible();
  // Not what stands out while there are only more folders.
  await expect(dialog.getByRole("button", { name: "Import all of Trips" })).not.toHaveClass(/primary/);
  await dialog.getByRole("button", { name: "Lisbon" }).click();
  await expect(dialog.getByText("1 photo or video here.")).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Import this folder" })).toHaveClass(/primary/);
  await dialog.getByRole("button", { name: "Import this folder" }).click();
  await expect(page.getByText("Added 4 items")).toBeVisible();
  expect(mac.sent("trips/1/import")).toEqual([{ kind: "dropbox", location: "id:3", label: "Lisbon" }]);
  expect(new URL(page.url()).search).toBe("");
});

test("Dropbox can be looked through and disconnected", async ({ page, mac }) => {
  mac.dropbox = { ...mac.dropbox, connected: true, name: "sam@example.com" };
  await add(page);
  await page.getByRole("button", { name: /In Dropbox/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Signed in as sam@example.com")).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Import this folder" })).toBeHidden();
  await dialog.getByRole("button", { name: "Camera Uploads" }).click();
  await expect(dialog.getByText("38 photos and videos here.")).toBeVisible();
  await dialog.getByRole("button", { name: "Back to Dropbox" }).click();
  await dialog.getByRole("button", { name: "Disconnect" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("button", { name: /In Dropbox/ })).toContainText("Sign in");
});

test("Dropbox is set up once with its key", async ({ page, mac }) => {
  mac.dropbox = { ...mac.dropbox, configured: false };
  await add(page);
  await page.getByRole("button", { name: /In Dropbox/ }).click();
  await expect(page.getByText("http://localhost:3000/api/sources/dropbox/callback")).toBeVisible();
  await page.getByLabel("App key").fill("abc123def456");
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByRole("dialog").getByText("Signed in as")).toBeVisible();
  expect(mac.sent("sources/dropbox").map((b) => b.action)).toEqual(["setup", "connect"]);
});

test("Google Drive is set up once, says when it's off at Google, and opens with its folders", async ({ page, mac }) => {
  mac.drive = { ...mac.drive, configured: false };
  mac.driveProblem = "The Google Drive API isn't on yet for your project at Google. Turn it on, wait a few minutes and try again.";
  await add(page);
  await page.getByRole("button", { name: /In Google Drive/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator("ol").getByRole("listitem")).toHaveCount(4);
  await dialog.getByText("If Google shows a warning").click();
  await expect(dialog.getByText("signs you out every 7 days")).toBeVisible();
  await dialog.getByRole("button", { name: "Choose the file" }).click();
  await dialog.getByRole("button", { name: "Sign in to Google" }).click();
  await expect(dialog.getByRole("alert").filter({ hasText: "isn't on yet" })).toBeVisible();
  await expect(dialog.getByRole("link", { name: "Google Drive API" })).toHaveAttribute("href", "https://console.cloud.google.com/apis/library/drive.googleapis.com");
  mac.driveProblem = "";
  await dialog.getByRole("button", { name: "Try again" }).click();
  await dialog.getByRole("button", { name: "Shared with me" }).click();
  await expect(dialog.getByText("There are no folders here.")).toBeVisible();
  // It only shows what others shared, so there's nothing to import as a whole.
  await expect(dialog.getByRole("button", { name: "Import this folder" })).toBeHidden();
  await dialog.getByRole("button", { name: "Back to Google Drive" }).click();
  await dialog.getByRole("button", { name: "My Drive" }).click();
  await dialog.getByRole("button", { name: "Lisbon" }).click();
  await expect(dialog.getByText("212 photos and videos here. Folders inside are imported too.")).toBeVisible();
  await dialog.getByRole("button", { name: "Import this folder" }).click();
  await expect(page.getByText("Added 4 items")).toBeVisible();
  expect(mac.sent("trips/1/import")).toEqual([{ kind: "drive", location: "1lisbon", label: "Lisbon" }]);
  expect(mac.sent("sources/drive").map((b) => b.action)).toEqual(["setup", "connect"]);
});

test("a folder in Google Drive can be opened with its link", async ({ page, mac }) => {
  mac.drive = { ...mac.drive, connected: true, name: "sam@example.com" };
  await add(page);
  await page.getByRole("button", { name: /In Google Drive/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Signed in as sam@example.com. Importing changes nothing there.")).toBeVisible();
  const link = dialog.getByLabel("Or paste the link of a folder");
  await link.fill("https://example.com/folder");
  await dialog.getByRole("button", { name: "Open" }).click();
  await expect(page.getByText("That isn't a link to Google Drive")).toBeVisible();
  await link.fill("https://drive.google.com/drive/folders/1lisbon");
  await dialog.getByRole("button", { name: "Open" }).click();
  await expect(dialog.getByRole("heading", { name: "Lisbon" })).toBeVisible();
  await dialog.getByRole("button", { name: "Import this folder" }).click();
  await expect.poll(() => mac.sent("trips/1/import")).toEqual([{ kind: "drive", location: "1lisbon", label: "Lisbon" }]);
});

test("a sign-in that was cancelled says so, once", async ({ page }) => {
  await page.goto("/trips/1/add?connected=dropbox&problem=cancelled");
  await expect(page.getByRole("alert").filter({ hasText: "cancelled" })).toBeVisible();
  await expect(page.getByRole("dialog")).toBeHidden();
  await page.reload();
  await expect(page.getByRole("button", { name: /In Dropbox/ })).toBeVisible();
  await expect(page.getByText("cancelled")).toBeHidden();
});

test("photos chosen in Google Photos come in once that's done, after hearing what it costs", async ({ page, mac, context, isMobile }) => {
  // Google's own page isn't opened from a test.
  await context.route("https://photos.google.com/**", (route) => route.fulfill({ contentType: "text/html", body: "<title>Google Photos</title>" }));
  mac.importResult = { added: 9, duplicates: 0, problems: [], google: { alike: 2, still: 1 } };
  await add(page);
  await page.getByRole("button", { name: /In Google Photos/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("button", { name: /Choose some photos/ })).toContainText("without the place where they were taken, and videos aren't the originals");
  await dialog.getByRole("button", { name: /Choose some photos/ }).click();
  await expect(dialog.getByText("Takeout has everything")).toBeVisible();
  await expect(dialog.getByRole("link", { name: "Google Photos Picker API" })).toBeVisible();
  await dialog.getByRole("button", { name: "Sign in to Google" }).click();
  // Google's sign-in is skipped, and it comes back right here.
  const link = dialog.getByRole("link", { name: "Open Google Photos" });
  const tab = context.waitForEvent("page");
  await link.click();
  expect(new URL((await tab).url()).pathname).toBe(isMobile ? "/picker/1" : "/picker/1/autoclose");
  await expect(dialog.getByText("Waiting until you press Done")).toBeVisible();
  expect(mac.sent("trips/1/import")).toEqual([]);
  mac.picking = { page: "https://photos.google.com/picker/1", session: "s1", picked: true, every: 0.1 };
  await expect(page.getByText("Added 9 items")).toBeVisible();
  await expect(dialog).toBeHidden();
  expect(mac.sent("trips/1/import")).toEqual([{ kind: "google", location: "s1", label: expect.stringMatching(/^Chosen \d+ \w+$/) }]);
  await expect(page.getByText("2 photos look like ones this trip already has")).toBeVisible();
  await expect(page.getByText("1 Live Photo came without its video")).toBeVisible();
});

test("Google Photos is set up once, says when its Picker is off, and starts over when Google stopped waiting", async ({ page, mac }) => {
  mac.picker = { ...mac.picker, configured: false };
  mac.pickerProblem = "The Google Photos Picker API isn't on yet for your project at Google.";
  await add(page);
  const dialog = page.getByRole("dialog");
  await page.getByRole("button", { name: /In Google Photos/ }).click();
  await dialog.getByRole("button", { name: /Choose some photos/ }).click();
  await expect(dialog.getByRole("listitem")).toHaveCount(4);
  await dialog.getByRole("button", { name: "Choose the file" }).click();
  await dialog.getByRole("button", { name: "Sign in to Google" }).click();
  await expect(dialog.getByRole("alert").filter({ hasText: "isn't on yet" })).toBeVisible();
  await expect(dialog.getByRole("link", { name: "Google Photos Picker API" })).toHaveAttribute("href", /photospicker/);
  mac.pickerProblem = "";
  await dialog.getByRole("button", { name: "Try again" }).click();
  await expect(dialog.getByRole("link", { name: "Open Google Photos" })).toBeVisible();
  mac.picking = { over: true };
  await dialog.getByRole("button", { name: "Start again" }).click();
  await expect(dialog.getByRole("link", { name: "Open Google Photos" })).toBeVisible();
  await dialog.getByRole("button", { name: "Disconnect" }).click();
  await expect(dialog).toBeHidden();
  expect(mac.sent("sources/google").map((b) => b.action)).toEqual(["setup", "connect", "disconnect"]);
});

test("Takeout is still there for everything in Google Photos", async ({ page }) => {
  await add(page);
  await page.getByRole("button", { name: /In Google Photos/ }).click();
  await page.getByRole("button", { name: /Download with Takeout/ }).click();
  await page.getByRole("button", { name: "Choose a zip" }).click();
  await expect(page.getByText(/Added \d+ items/)).toBeVisible();
});

test("Google Photos opens at the days of the trip or a search, and what's downloaded there comes in", async ({ page, mac, context, isMobile }) => {
  test.skip(isMobile, "The download has to end up on the Mac");
  await context.route("https://photos.google.com/**", (route) => route.fulfill({ contentType: "text/html", body: "<title>Google Photos</title>" }));
  await add(page);
  await page.getByRole("button", { name: /In Google Photos/ }).click();
  await page.getByRole("button", { name: /Find them by date or search/ }).click();
  const dialog = page.getByRole("dialog");
  const link = dialog.getByRole("link", { name: "Open Google Photos" });
  const search = async () => decodeURIComponent((await link.getAttribute("href"))!);
  await expect.poll(search).toBe("https://photos.google.com/search/after:2026-04-30 before:2026-05-04");
  await dialog.getByLabel("From").fill("2026-05-02");
  await dialog.getByLabel("Search, if you like").fill("beach");
  await expect.poll(search).toBe("https://photos.google.com/search/beach after:2026-05-01 before:2026-05-04");
  const other = context.waitForEvent("page");
  await link.click();
  await (await other).close();
  await expect(dialog.getByText("Waiting for the download in Downloads")).toBeVisible();
  const file = (n: number, files: number) => ({ path: `/Users/sam/Downloads/Photos-00${n}.zip`, name: `Photos-00${n}.zip`, count: files, size: 2.1e9, at: "2026-05-09T14:32:00" });
  mac.downloads.found = [file(2, 40), file(1, 312)];
  await dialog.getByRole("button", { name: "Add 312 files from Photos-001.zip" }).click();
  await expect(dialog.getByRole("button", { name: /Photos-001/ })).toBeHidden();
  mac.downloads.found = [file(2, 40)];
  await dialog.getByRole("button", { name: "Add 40 files from Photos-002.zip" }).click();
  await expect(dialog).toBeHidden();
  expect(mac.sent("trips/1/import")).toEqual([1, 2].map((n) => ({ kind: "takeout", location: `/Users/sam/Downloads/Photos-00${n}.zip`, label: "Google Photos, beach" })));
});

test("dates can be cleared to search by words only", async ({ page, isMobile }) => {
  test.skip(isMobile, "The download has to end up on the Mac");
  await add(page);
  await page.getByRole("button", { name: /In Google Photos/ }).click();
  await page.getByRole("button", { name: /Find them by date or search/ }).click();
  await expect(page.getByLabel("From")).toHaveValue("2026-05-01");
  await page.getByLabel("From").fill("");
  await page.getByLabel("To", { exact: true }).fill("");
  await page.getByLabel("Search, if you like").fill("Lisbon trams");
  await expect(page.getByRole("link", { name: "Open Google Photos" })).toHaveAttribute("href", "https://photos.google.com/search/Lisbon%20trams");
});

test.describe("on a phone", () => {
  test.use({ userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X)" });
  test("Google Photos opens there too, for the same account", async ({ page, mac }) => {
    mac.picker = { ...mac.picker, connected: true };
    await add(page);
    await page.getByRole("button", { name: /In Google Photos/ }).click();
    await expect(page.getByRole("button", { name: /Find them by date/ })).toBeHidden();
    await page.getByRole("button", { name: /Choose some photos/ }).click();
    await expect(page.getByText("signed in to the same Google account as the Mac")).toBeVisible();
    await expect(page.getByRole("link", { name: "Open Google Photos" })).toHaveAttribute("href", "https://photos.google.com/picker/1");
  });
});

test("a source with more to give can be imported from again", async ({ page, mac }) => {
  mac.dropbox = { ...mac.dropbox, connected: true };
  mac.sources.push({ id: 7, kind: "dropbox", label: "Lisbon", managed: true, count: 2, problems: [], again: true });
  await add(page);
  await page.getByRole("button", { name: "Import from Lisbon again" }).click();
  await expect.poll(() => mac.sent("trips/1/import")).toEqual([{ again: 7 }]);
});

test("a phone is shown a code, and AirDrop and a cable are next to it", async ({ page, mac }) => {
  mac.airdrop.deliveries = [{ from: 1000, to: 1300, at: new Date().toISOString().slice(0, 11) + "00:05:00", count: 12 }];
  await add(page);
  await page.getByRole("button", { name: /On a(nother)? phone/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("img", { name: "QR code with the link" })).toBeVisible();
  await dialog.getByRole("button", { name: "Cable" }).click();
  await expect(dialog.getByRole("button", { name: "Import from Test camera" })).toBeVisible();
  await dialog.getByRole("button", { name: "AirDrop", exact: true }).click();
  await expect(dialog.getByText("All Photos Data")).toBeVisible();
  expect(mac.sent("trips/1/import")).toEqual([]);
  await dialog.getByRole("button", { name: "In Downloads" }).click();
  await dialog.getByRole("button", { name: /Add 12 items/ }).click();
  await expect.poll(() => mac.sent("trips/1/import")).toEqual([{ kind: "airdrop", location: "/Users/sam/Downloads", label: "AirDrop", only: [1000, 1300] }]);
});

test("the page offers what AirDrop brought, and says what a phone kept back", async ({ page, mac }) => {
  mac.airdrop = { folder: "/Users/sam/Downloads", deliveries: [{ from: 1, to: 2, at: "2026-05-01T14:32:00", count: 3 }] };
  mac.importResult = { added: 3, duplicates: 0, problems: [], icloud: true, lost: { clip: 2, place: 1 } };
  await add(page);
  await page.getByRole("button", { name: /Add 3 items from/ }).click();
  await expect(page.getByText("2 Live Photos arrived without their video.")).toBeVisible();
  await expect(page.getByText("1 photo doesn't say where it was taken.")).toBeVisible();
  await expect(page.getByText(/only in iCloud/)).toBeVisible();
});

const photo = (name: string, size: number) => ({ name, mimeType: "image/jpeg", buffer: Buffer.alloc(size, name) });

test("a phone that isn't signed in sends photos", async ({ page, mac }) => {
  mac.signedIn = false;
  mac.outcome = { lost: ["clip"] };
  await page.goto("/send?trip=1#pass");
  await expect(page.getByText("To Test trip, on the Mac")).toBeVisible();
  await page.getByLabel("Photos and videos").setInputFiles([photo("a.jpg", 2500), photo("b.jpg", 10)]);
  await expect(page.getByText("2 items added to the trip.")).toBeVisible();
  await expect(page.getByText("2 Live Photos arrived without their video.")).toBeVisible();
  // Two go at a time, so the small one can be first.
  expect([...mac.received.values()].sort((a, b) => a.name.localeCompare(b.name))).toEqual([
    { name: "a.jpg", size: 2500, have: 2500 },
    { name: "b.jpg", size: 10, have: 10 },
  ]);
  await page.reload();
  await expect(page.getByRole("button", { name: "Choose photos and videos" })).toBeVisible();
  await expect(page.getByText("weren't sent last time")).toBeHidden();
});

test("sending waits without a connection, and picks up after the page is closed", async ({ page, mac }) => {
  await page.goto("/send?trip=1#pass");
  await expect(page.getByText("To Test trip")).toBeVisible();
  mac.offline = true;
  await page.getByLabel("Photos and videos").setInputFiles([photo("a.jpg", 2500)]);
  await expect(page.getByText(/Can't reach the Mac/)).toBeVisible();
  mac.offline = false;
  await page.reload();
  await expect(page.getByText(/weren't sent last time/)).toBeVisible();
  await page.getByLabel("Photos and videos").setInputFiles([photo("a.jpg", 2500)]);
  await expect(page.getByText("1 item added to the trip.")).toBeVisible();
});

test("an old code says to scan again", async ({ page, mac }) => {
  mac.inviteWorks = false;
  await page.goto("/send?trip=1#old");
  await expect(page.getByRole("alert").filter({ hasText: "Scan the code on the Mac again" })).toBeVisible();
});

const importing = (state: "running" | "queued") => ({ id: 1, kind: "import" as const, state, done: 12, total: 400, message: "", error: "", result: {} });

test("an import can be stopped, and says what stays", async ({ page, mac }) => {
  mac.jobs = [importing("running")];
  await page.goto("/trips/1");
  await expect(page.getByText("12 of 400")).toBeVisible();
  await expect(page.getByText(/keeps what's already here/)).toBeVisible();
  await page.getByRole("button", { name: "Stop adding photos" }).click();
  await expect(page.getByRole("dialog")).toBeHidden();
  await expect(page.getByText("Stopping", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Stop adding photos" })).toBeDisabled();
  mac.jobs = [{ ...importing("running"), id: 2, kind: "analyze", state: "done" }, { ...importing("running"), state: "stopped" as const, result: { added: 12 } }];
  await expect(page.getByText(/Stopped. 12 items were added and stay in the trip/)).toBeVisible();
  await expect(page.getByRole("alert").filter({ hasText: "stopped" })).toBeHidden();
  // Old news once something else was done.
  mac.jobs = [{ ...importing("running"), id: 3, kind: "finish", state: "done" }, ...mac.jobs];
  await page.reload();
  await expect(page.getByRole("list", { name: "Days" })).toBeVisible();
  await expect(page.getByText(/Stopped/)).toBeHidden();
});

test("one that waits its turn can be stopped too, and a phone's says how to carry on", async ({ page, mac }) => {
  mac.jobs = [importing("queued")];
  await add(page);
  await page.getByRole("button", { name: "Stop adding photos" }).click();
  await expect(page.getByText(/Stopped. Nothing was added/)).toBeVisible();
  mac.jobs = [{ ...importing("running"), state: "stopped" as const, result: { added: 1, phone: "Alex's iPhone", waiting: 3 } }];
  await page.reload();
  await expect(page.getByText(/3 more items from Alex's iPhone wait on this Mac.*won't start it again by itself/)).toBeVisible();
});

test("only the owner can stop an import", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  mac.jobs = [importing("running")];
  await page.goto("/trips/1");
  await expect(page.getByText("12 of 400")).toBeVisible();
  await expect(page.getByRole("button", { name: "Stop adding photos" })).toBeHidden();
});

test("a phone says when the Mac stopped, and goes on once it's allowed to", async ({ page, mac }) => {
  mac.paused = true;
  await page.goto("/send?trip=1#pass");
  await page.getByLabel("Photos and videos").setInputFiles([photo("a.jpg", 2500)]);
  await expect(page.getByText("Stopped on the Mac")).toBeVisible();
  await expect(page.getByText(/press Import again/)).toBeVisible();
  mac.paused = false;
  await expect(page.getByText("1 item added to the trip.")).toBeVisible();
});

test("sorting can start while the rest is still coming in", async ({ page, mac }) => {
  mac.jobs = [{ id: 1, kind: "import", state: "running", done: 30, total: 900, message: "", error: "", result: {} }];
  await add(page);
  await expect(page.getByRole("link", { name: "Start sorting 6 ready" })).toHaveAttribute("href", "/trips/1/sort");
});
