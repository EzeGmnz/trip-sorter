import { expect, test } from "./mac";

const add = (page: import("@playwright/test").Page) => page.goto("/trips/1/add");

test("Dropbox comes straight back with its folders open", async ({ page, mac }) => {
  await add(page);
  await page.getByRole("button", { name: /In Dropbox/ }).click();
  // The second tap is on Dropbox's own page. It comes back with the folders open.
  await page.getByRole("button", { name: "Trips" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Folders inside are imported too")).toBeVisible();
  await dialog.getByRole("button", { name: "Lisbon" }).click();
  await expect(dialog.getByText("1 photo or video here.")).toBeVisible();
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

test("a sign-in that was cancelled says so, once", async ({ page }) => {
  await page.goto("/trips/1/add?connected=dropbox&problem=cancelled");
  await expect(page.getByRole("alert").filter({ hasText: "cancelled" })).toBeVisible();
  await expect(page.getByRole("dialog")).toBeHidden();
  await page.reload();
  await expect(page.getByRole("button", { name: /In Dropbox/ })).toBeVisible();
  await expect(page.getByText("cancelled")).toBeHidden();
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
