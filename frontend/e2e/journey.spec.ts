import type { JourneyPlace } from "../lib/api";
import { expect, test, type Mac } from "./mac";

const place = (id: number, name: string, more: Partial<JourneyPlace> = {}): JourneyPlace => ({
  id,
  name,
  when: "Friday 1 May 2026",
  out: false,
  placed: true,
  by_hand: false,
  how: "",
  first: id === 1,
  photos: [1, 2].map((n) => ({ id: n + 2 * (id - 1), v: 1, color: null, out: false, large: n === 1 })),
  ...more,
});

const travelled = (mac: Mac, more: object = {}) => {
  mac.parts = [
    { id: 1, name: "Sintra" },
    { id: 2, name: "Lisbon" },
  ];
  mac.change(1, { part: 1 });
  mac.change(3, { part: 2 });
  Object.assign(mac.journey, { places: [place(1, "Sintra"), place(2, "Lisbon")], ...more });
};
const places = (page: import("@playwright/test").Page) => page.getByRole("region", { name: "Places" });

test("the map is only fetched after saying what that tells, and the wait can be stopped", async ({ page, mac }) => {
  travelled(mac);
  await page.goto("/trips/1");
  await page.getByRole("link", { name: /Journey/ }).click();
  await expect(page.getByText(/roughly where the trip was. Nothing about your photos is sent/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Make the page" })).toBeDisabled();
  expect(mac.sent("trips/1/journey")).toEqual([]);
  await page.getByRole("button", { name: "Get the map" }).click();
  await expect(page.getByRole("region", { name: "Progress" })).toContainText("25%");
  await page.getByRole("button", { name: "Stop" }).click();
  await expect(page.getByText("Stopped. Nothing half made was left behind.")).toBeVisible();
});

test("it can be seen before it's made, and a place, a photo and how they went can change", async ({ page, mac }) => {
  travelled(mac, { land: true, missing: 0 });
  await page.goto("/trips/1/journey");
  await expect(page.frameLocator("iframe").getByText("The journey itself")).toBeVisible();
  await places(page).getByRole("button", { name: /Lisbon/ }).click();
  await page.getByLabel("How you got here").selectOption({ label: "By train" });
  await page.getByRole("button", { name: "Photo 2, in the journey" }).click();
  await expect(page.getByRole("button", { name: "Photo 2, left out" })).toBeVisible();
  await page.getByRole("button", { name: "Done" }).click();
  await expect(places(page).getByRole("button", { name: /Lisbon/ })).toContainText("1 photo, by train");
  await places(page).getByRole("button", { name: /Sintra/ }).click();
  await expect(page.getByLabel("How you got here")).toBeHidden();
  await page.getByRole("button", { name: "Leave this place out" }).click();
  await page.getByRole("button", { name: "Done" }).click();
  await expect(places(page).getByRole("button", { name: /Sintra/ })).toContainText("left out");
  await page.getByRole("button", { name: "Exact" }).click();
  await expect(page.getByText(/can see exactly where each photo was taken/)).toBeVisible();
  await page.getByRole("button", { name: "Make the page" }).click();
  await expect(page.getByRole("region", { name: "Progress" })).toContainText("Making the page");
  expect(mac.sent("trips/1/journey").at(-1)).toEqual({ action: "make", what: "page" });
});

test("a place nobody knows the spot of is found by its name", async ({ page, mac }) => {
  travelled(mac, { places: [place(1, "Sintra", { placed: false })] });
  await page.goto("/trips/1/journey");
  await expect(page.getByText("Nothing says where Sintra was.")).toBeVisible();
  await page.getByRole("button", { name: "Say where Sintra was" }).click();
  await page.getByRole("button", { name: "Find" }).click();
  const map = page.getByRole("group", { name: /^Map/ });
  await expect(map.locator("img").first()).toBeVisible();
  // While the next level is on its way, the squares that are here stand in for it, and it says that it's loading.
  let go = () => {};
  const held = new Promise<void>((done) => (go = done));
  await page.route("**/api/trips/1/journey", async (route) => (await held, route.fallback()));
  await expect(page.getByText("Move the map until the pin is on the place.")).toBeVisible();
  await page.getByRole("button", { name: "Zoom in" }).click();
  await expect(page.getByText("Loading the map")).toBeVisible();
  await expect(map.locator("img").first()).toBeVisible();
  go();
  await expect(page.getByText("Move the map until the pin is on the place.")).toBeVisible();
  await map.press("ArrowRight");
  await page.getByRole("button", { name: "Put it here" }).click();
  await expect(page.getByRole("button", { name: "Get the map" })).toBeVisible();
  const { spot } = mac.sent("trips/1/journey").at(-1) as { spot: [number, number] };
  expect(spot[0]).toBeGreaterThan(0.474);
  expect(spot[1]).toBeCloseTo(0.383, 5);
});

test("a file that's behind can be made again, and an edited one isn't removed", async ({ page, mac }) => {
  const file = { size: 13e6, seconds: null, at: "2026-05-02T10:00:00", key: "abc", edited: false, changed: true };
  travelled(mac, { land: true, missing: 0, made: [{ ...file, what: "page", name: "Test trip.html" }, { ...file, what: "tall", name: "Test trip, upright.mp4", edited: true, changed: false }] });
  await page.goto("/trips/1/journey");
  await expect(page.getByText(/Test trip.html, 13 MB. The trip changed/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Remove the upright video" })).toBeHidden();
  await page.getByRole("button", { name: "Remove the page" }).click();
  await expect(page.getByRole("button", { name: "Make the page" })).toBeVisible();
});

test("someone else can't make one", async ({ page, mac }) => {
  travelled(mac);
  mac.me = { id: 2, name: "Alex", role: "voter" };
  await page.goto("/trips/1");
  await expect(page.getByRole("link", { name: /Journey/ })).toBeHidden();
  await page.goto("/trips/1/journey");
  await expect(page.getByText("Only the trip owner")).toBeVisible();
});
