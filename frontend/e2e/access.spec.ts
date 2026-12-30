import type { Locator, Page } from "@playwright/test";
import type { ArchiveDrive } from "../lib/api";
import { card, expect, test } from "./mac";

/** What a screen reader was told last. */
const said = (page: Page) => page.getByTestId("said");
const button = (at: Page | Locator, name: string | RegExp) => at.getByRole("button", { name, exact: typeof name === "string" });

/** Presses it the way someone does who only has a keyboard. */
async function press(what: Locator, key = "Enter") {
  await what.focus();
  await what.press(key);
}

const photos = (mac: { change: (id: number, more: object) => void }, choice?: string) => [1, 2, 3, 4, 5, 6].forEach((id) => mac.change(id, { taken: `2026-05-01T09:3${id}:00`, ...(choice ? { votes: { 1: choice } } : {}) }));

test("the ring around what has the focus is only for a keyboard, also where a dialog or the grid moved it", async ({ page, isMobile }) => {
  await page.goto("/trips/1/grid");
  const close = button(page.getByRole("dialog"), "Close");
  const tile = page.locator('[data-id="1"] button');
  const tap = (what: Locator) => (isMobile ? what.tap() : what.click());
  await tap(tile);
  await expect(close).toBeFocused();
  await expect(close).toHaveCSS("outline-style", "none");
  await tap(close);
  await expect(tile).toBeFocused();
  await expect(tile).toHaveCSS("outline-style", "none");
  // The next key says that there's a keyboard, and so does opening with one.
  await page.keyboard.press("Enter");
  await expect(close).toBeFocused();
  await expect(close).toHaveCSS("outline-style", "solid");
  await page.keyboard.press("Escape");
  await expect(tile).toBeFocused();
  await expect(tile).toHaveCSS("outline-style", "solid");
});

test("someone who taps a dialog open sees where they type", async ({ page, isMobile }) => {
  await page.goto("/trips/1/grid");
  const open = button(page, "Search");
  await (isMobile ? open.tap() : open.click());
  await expect(page.getByRole("searchbox")).toBeFocused();
  await page.goto("/people");
  const name = page.getByPlaceholder("Their name");
  await (isMobile ? name.tap() : name.click());
  await expect(name).toHaveCSS("outline-style", "solid");
});

test("each page has a name of its own, and a link takes the keyboard to its title", async ({ page }) => {
  await page.goto("/trips/1");
  await expect(page).toHaveTitle("Test trip - Trip Sorter");
  await press(page.getByRole("link", { name: /^Grid/ }).first());
  await expect(page.getByRole("heading", { level: 1, name: "Grid" })).toBeFocused();
  await expect(page).toHaveTitle("Grid - Trip Sorter");
  // Nothing sets it back a moment later.
  await page.waitForTimeout(500);
  await expect(page).toHaveTitle("Grid - Trip Sorter");
  for (const [path, title] of [["/", "Trips"], ["/trips/1/sort", "Sort Test trip"], ["/trips/1/finish", "Finish"], ["/people", "People"]]) {
    await page.goto(path);
    await expect(page).toHaveTitle(`${title} - Trip Sorter`);
  }
});

test("sorting says what was chosen and which photo is next, and undo gives the keyboard back", async ({ page, mac }) => {
  photos(mac);
  mac.change(2, { soft: true });
  await page.goto("/trips/1/sort");
  await expect(card(page)).toHaveAttribute("data-id", "1");
  await expect(card(page).getByRole("img")).toHaveAccessibleName("Photo, Fri 1 May 09:31, P1.jpg");
  await expect(said(page)).toBeEmpty();
  const album = page.locator('[data-choice="album"][aria-keyshortcuts]');
  await press(album);
  await expect(said(page)).toHaveText("Album. Photo, Fri 1 May 09:32, may be blurry.");
  await expect(album).toBeFocused();
  await press(button(page, "Undo"));
  await expect(said(page)).toHaveText("Undone. Photo, Fri 1 May 09:31.");
  await expect(button(page, "Undo")).toBeDisabled();
  await expect(page.locator("[data-choice]:focus")).toHaveCount(1);
});

test("once everything is sorted, the keyboard is on what comes next", async ({ page, mac }) => {
  photos(mac, "album");
  mac.change(6, { votes: {} });
  await page.goto("/trips/1/sort");
  await press(page.locator('[data-choice="album"][aria-keyshortcuts]'));
  await expect(page.getByRole("heading", { name: "All sorted" })).toBeFocused();
  await expect(said(page)).toHaveText("Album. That was the last one.");
});

test("comparing two at a time keeps the keyboard on the same side", async ({ page, mac }) => {
  photos(mac, "maybe");
  await page.goto("/trips/1/compare");
  const keep = page.locator("figcaption button");
  await expect(keep).toHaveCount(2);
  await press(keep.first());
  await expect(said(page)).toHaveText(/^Pair 2 of 3\. Photo, Fri 1 May 09:3\d\. Photo, Fri 1 May 09:3\d\.$/);
  await expect(page.locator("figcaption button:focus")).toHaveCount(1);
  await press(button(page, "Undo"));
  await expect(said(page)).toHaveText(/^Pair 1 of 3\./);
  await expect(page.locator("figcaption button:focus")).toHaveCount(1);
});

test("choosing among similar shots goes on with the next set", async ({ page, mac }) => {
  photos(mac);
  for (const id of [1, 2]) mac.change(id, { group: 5, sharp: id === 2 ? 0.9 : 0.1 });
  for (const id of [3, 4]) mac.change(id, { group: 6 });
  mac.groups = { 5: false, 6: false };
  await page.goto("/trips/1/duplicates");
  await expect(page.getByText("1 of 2", { exact: true }).first()).toBeVisible();
  await page.keyboard.press("2");
  await press(button(page, "Keep 1, reject 1"));
  await expect(said(page)).toHaveText("Set 2 of 2. 2 shots, Photo, Fri 1 May 09:33.");
  await expect(page.locator("button:focus")).toHaveCount(1);
  await page.keyboard.press("1");
  await press(button(page, "Keep 1, reject 1"));
  await expect(page.getByRole("heading", { name: "Nothing left to choose" })).toBeFocused();
});

test("in the grid a photo says when it was taken, and going on says which one it is now", async ({ page, mac }) => {
  photos(mac);
  await page.goto("/trips/1/grid");
  await press(button(page, "Photo P1.jpg, not sorted, 09:31"));
  const dialog = page.getByRole("dialog");
  await press(button(dialog, "Next"));
  await expect(said(page)).toHaveText("Photo, Fri 1 May 09:32, P2.jpg, not sorted, 2 of 6");
  // It's where a screen reader still hears it: a dialog takes the page behind it away.
  await expect(dialog.getByTestId("said")).toHaveCount(1);
  await press(button(dialog, "Previous"));
  await expect(button(dialog, "Previous")).toBeDisabled();
  await expect(dialog.locator("button:focus")).toHaveCount(1);
  await page.keyboard.press("Escape");
  await press(button(page, "Select"));
  await expect(button(page, "Select all 6")).toBeFocused();
  await press(button(page, "Done"));
  await expect(button(page, "Select")).toBeFocused();
});

test("what goes wrong while a photo is open shows on top of it", async ({ page, mac }) => {
  await page.goto("/trips/1/grid");
  await page.getByRole("button", { name: /^Photo P1/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  mac.missing.add(1);
  await dialog.getByRole("button", { name: /Download/ }).click();
  const close = button(page, "Close message");
  await expect(close).toBeVisible();
  await expect(page.getByRole("alert").filter({ hasText: "The original isn't available" })).toBeVisible();
  // Not only there, but in front.
  await expect.poll(() => close.evaluate((e) => { const r = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); })).toBe(true);
  await close.click();
  await expect(close).toBeHidden();
  await expect(dialog).toBeVisible();
});

test("moving a story says its new place, and the keyboard stays with it", async ({ page, mac }) => {
  photos(mac, "share");
  await page.goto("/trips/1/share");
  await press(button(page, "Story 5, Photo, Fri 1 May 09:35, P5.jpg"));
  const dialog = page.getByRole("dialog");
  // A phone shows one group of its controls at a time.
  if (await button(dialog, "Order").isVisible()) await press(button(dialog, "Order"));
  await press(button(dialog, "Later"));
  await expect(said(page)).toHaveText("Story 6 of 6.");
  await expect(button(dialog, "Later")).toBeDisabled();
  await expect(dialog.locator("button:focus")).toHaveCount(1);
});

test("finishing says when it's done, and the keyboard is on what came of it", async ({ page, mac }) => {
  photos(mac, "album");
  await page.goto("/trips/1/finish");
  await press(button(page, "Finish trip"));
  await expect(page.getByRole("heading", { name: "The folders are made" })).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.activeElement?.tagName)).not.toBe("BODY");
});

test("starting an import keeps the keyboard on that page", async ({ page, mac }) => {
  await page.goto("/trips/1/add");
  await press(button(page, /In a folder on this Mac/));
  await press(button(page.getByRole("dialog"), /Use where they are/));
  await expect.poll(() => mac.sent("trips/1/import").length).toBe(1);
  await expect(page.getByRole("dialog")).toBeHidden();
  // On the title of the list, or back on the button if that could be pressed again in time.
  await expect.poll(() => page.evaluate(() => document.activeElement?.textContent)).toMatch(/^(Where are the photos\?|In a folder on this Mac.*)$/);
});

test("after the last confirmation the keyboard is still at that step", async ({ page, mac }) => {
  const drive: ArchiveDrive = { id: "A", name: "Old photos", free: 1.2e12, why: "", folder: "Trip archive", left: { album: 0, originals: 0 }, too_big: 0 };
  photos(mac, "album");
  mac.trip.finished = true;
  mac.space.album_verified = true;
  mac.archives.drives = [drive];
  mac.archives.archives = [{ id: 1, drive: "A", name: "Old photos", folder: "Trip archive/Test trip", connected: true, whole: true, files: 420, originals: true, archived_at: "2026-05-04T10:20:00", checked_at: null, problems: [], damage: [], away: { files: 0, bytes: 0, lost: 0, without: [], needed: false } }];
  await page.goto("/trips/1/finish");
  const dialog = page.getByRole("dialog");
  const through = async (first: string, last: string) => {
    await press(button(page, first));
    await expect(button(dialog, "Cancel")).toBeFocused();
    for (const step of [2, 3]) {
      await expect(button(dialog, "Continue")).toBeEnabled();
      await press(button(dialog, "Continue"), "Space");
      await expect(dialog.getByText(`Step ${step} of 3`)).toBeVisible();
      await expect(button(dialog, "Cancel")).toBeFocused();
    }
    await dialog.getByRole("textbox").fill("Test trip");
    await expect(button(dialog, last)).toBeEnabled();
    await press(button(dialog, last), "Space");
    await expect(dialog).toBeHidden();
  };
  const place = () => page.evaluate(() => document.activeElement?.closest("section")?.querySelector("h2, h3")?.textContent);
  await press(button(page, "Check the camera or card"));
  await through("Delete from camera or card", "Delete 5 files");
  await expect(page.getByText("Deleted 5 files from the camera or card.")).toBeVisible();
  await expect.poll(place).toBe("Free up the camera");
  await press(page.getByText("Free up this Mac"));
  await press(button(page, "Check what can go"));
  await through("Move to the Trash", "Move 400 files");
  await expect(page.getByText("Moved 400 files to the Trash.")).toBeVisible();
  await expect.poll(place).toBe("Archive on a drive");
});

test("the filters say how many photos are left", async ({ page, mac }) => {
  photos(mac);
  mac.change(1, { soft: true });
  await page.goto("/trips/1/grid");
  await page.getByRole("button", { name: /^Filters/ }).first().click();
  const panel = page.getByRole("region", { name: "Filters" });
  await expect(panel.getByRole("status")).toHaveText("6 items");
  await press(panel.getByRole("checkbox", { name: /blurry/i }), "Space");
  await expect(panel.getByRole("status")).toHaveText("1 item");
});

test("in a very small window the page scrolls and nothing lies on top of anything else", async ({ page, mac, isMobile }) => {
  test.skip(isMobile, "This is a Mac's window at 400%");
  photos(mac, "maybe");
  mac.change(1, { votes: {} });
  for (const id of [2, 3]) mac.change(id, { group: 5 });
  mac.groups = { 5: false };
  await page.setViewportSize({ width: 320, height: 256 });
  for (const path of ["sort", "duplicates", "compare"]) {
    await page.goto(`/trips/1/${path}`);
    await expect(page.locator("button[data-choice]:enabled").first()).toBeVisible();
    await page.waitForTimeout(400);
    const [hidden, wide] = await page.evaluate(() => {
      const covered = [...document.querySelectorAll<HTMLElement>("button:enabled, a[href]")].filter((e) => {
        if (!e.checkVisibility({ visibilityProperty: true }) || e.closest("nextjs-portal")) return false;
        e.scrollIntoView({ block: "center", inline: "center" });
        const r = e.getBoundingClientRect();
        return !e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
      });
      return [covered.map((e) => e.getAttribute("aria-label") ?? e.textContent), document.documentElement.scrollWidth];
    });
    expect({ path, hidden, wide }).toEqual({ path, hidden: [], wide: 320 });
  }
});

test("with less motion nothing that waits flickers", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/trips/1");
  await expect(page.getByRole("heading", { name: "Test trip" })).toBeVisible();
  const times = await page.evaluate(() => {
    const spinner = document.body.appendChild(Object.assign(document.createElement("p"), { className: "loading" }));
    const { animationName, animationIterationCount } = getComputedStyle(spinner, "::before");
    return [animationName !== "none", animationIterationCount];
  });
  expect(times).toEqual([true, "1"]);
});
