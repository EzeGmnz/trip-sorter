import { expect, test, type Mac } from "./mac";

const named = (page: import("@playwright/test").Page) => page.getByRole("list", { name: "Parts of the trip" });

test("the parts are found, and one without a name gets it", async ({ page, mac }) => {
  await page.goto("/trips/1");
  await page.getByRole("link", { name: /Find the places and activities/ }).click();
  await expect(page.getByText(/No photos are sent/)).toBeVisible();
  await page.getByRole("button", { name: "Find the parts" }).click();
  await expect(page.getByText("Finding the parts of the trip")).toBeVisible();
  mac.splitting = { state: "done", error: "" };
  mac.parts = [
    { id: 1, name: "Sintra" },
    { id: 2, name: "" },
  ];
  for (const id of [1, 2]) mac.change(id, { part: 1 });
  mac.guesses = new Map([[4, 2]]);
  await expect(named(page).getByRole("button", { name: /Sintra/ })).toContainText("2 items");
  await page.getByPlaceholder("Place or activity").fill("Surf lesson");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(named(page).getByRole("button", { name: /Surf lesson/ })).toContainText("1 item");
  await expect(page.getByText("What was this?")).toBeHidden();
  expect(mac.sent("trips/1/parts").at(-1)).toEqual({ action: "name", part: 2, name: "Surf lesson" });
});

test("a search that failed says why and can run again", async ({ page, mac }) => {
  mac.splitting = { state: "failed", error: "Something went wrong" };
  await page.goto("/trips/1/parts");
  await expect(page.getByRole("alert").filter({ hasText: "Something went wrong" })).toBeVisible();
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Finding the parts of the trip")).toBeVisible();
});

test("a part can be joined with another or removed", async ({ page, mac }) => {
  mac.splitting = { state: "done", error: "" };
  mac.parts = [
    { id: 1, name: "Sintra" },
    { id: 2, name: "Palace" },
  ];
  mac.change(1, { part: 1 });
  mac.change(2, { part: 2 });
  await page.goto("/trips/1/parts");
  await named(page).getByRole("button", { name: /Palace/ }).click();
  await page.getByLabel("Join with").selectOption({ label: "Sintra" });
  await expect(named(page).getByRole("button")).toHaveCount(1);
  await expect(named(page)).toContainText("2 items");
  await named(page).getByRole("button", { name: /Sintra/ }).click();
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  await page.getByRole("button", { name: "Remove part" }).click();
  await expect(named(page)).toBeHidden();
  expect(mac.items.every((m) => m.part === null)).toBe(true);
});

test("selected photos go in a new part, and the trip shows it", async ({ page, mac }) => {
  await page.goto("/trips/1/grid");
  await page.getByRole("button", { name: "Select", exact: true }).click();
  await page.getByRole("button", { name: /P1\.jpg/ }).click();
  await page.getByRole("button", { name: /P2\.jpg/ }).click();
  await page.getByRole("button", { name: "Part", exact: true }).click();
  await page.getByLabel("New part").fill("Sintra");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByText("2 items put in Sintra")).toBeVisible();
  expect(mac.sent("trips/1/parts")).toEqual([{ action: "put", media: [1, 2], name: "Sintra" }]);
  await page.goto("/trips/1");
  await page.getByRole("link", { name: /Sintra/ }).click();
  await expect(page).toHaveURL(/sort\?part=50/);
  await expect(page.getByRole("main").getByText("2 left")).toBeVisible();
});

test("someone else can sort by part but not change them", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  mac.parts = [{ id: 1, name: "Sintra" }];
  mac.change(1, { part: 1 });
  await page.goto("/trips/1");
  await expect(page.getByRole("link", { name: /Sintra/ })).toBeVisible();
  await expect(page.getByRole("link", { name: "Edit parts" })).toBeHidden();
  await page.goto("/trips/1/parts");
  await expect(page.getByText("Only the trip owner")).toBeVisible();
});

/** Three parts, where two are so close that they share a pin. */
function three(mac: Mac) {
  mac.splitting = { state: "done", error: "" };
  mac.parts = ["Sintra", "Palace", "Harbor"].map((name, n) => ({ id: n + 1, name }));
  for (const id of [1, 2, 3]) mac.change(id, { part: id });
}

test("the map shows where each part was, and pins in one spot can be told apart", async ({ page, mac }) => {
  three(mac);
  const both = { x: 100, y: 100, parts: [1, 2], count: 2, lent: 0 };
  mac.maps = {
    "": { pins: [both, { x: 300, y: 200, parts: [3], count: 1, lent: 1 }] },
    "only=1%2C2": { pins: [both] },
    "part=2": { pins: [{ x: 200, y: 150, parts: [], count: 1, lent: 0 }], own: 1, lent: 2, none: 1 },
  };
  await page.goto("/trips/1/parts");
  const map = page.getByRole("group", { name: "Map of the parts" });
  await expect(map.getByRole("button")).toHaveCount(2);
  await expect(page.getByText(/Map from Apple/)).toBeVisible();
  await expect(page.getByText(/A dashed edge/)).toBeVisible();
  const pin = (await map.getByRole("button", { name: "Harbor on the map" }).boundingBox())!;
  const box = (await map.boundingBox())!;
  expect(pin.width).toBeGreaterThanOrEqual(44);
  // To the pixel, because a pin beside its place is wrong on a map.
  expect(Math.abs(pin.x + pin.width / 2 - box.x - box.width * 0.75)).toBeLessThan(2);
  expect(Math.abs(pin.y + pin.height / 2 - box.y - (box.height * 2) / 3)).toBeLessThan(2);
  // Closer first, and when that doesn't help, a list.
  await map.getByRole("button", { name: "2 parts: Sintra, Palace" }).click();
  await expect(page.getByRole("button", { name: "Show the whole trip" })).toBeVisible();
  await page.getByRole("button", { name: "2 parts: Sintra, Palace" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Palace" }).click();
  await expect(page.getByRole("group", { name: "Map of Palace" })).toBeVisible();
  await expect(page.getByText("1 item says where it was taken. 2 items have the place of another from around the same time, marked with a ring. 1 item isn't on the map, because nothing says where.")).toBeVisible();
  await page.getByRole("button", { name: "Done" }).click();
  await page.getByRole("button", { name: "Show the whole trip" }).click();
  await expect(map.getByRole("button")).toHaveCount(2);
});

test("parts without a place are named, and a map that failed can be tried again", async ({ page, mac }) => {
  three(mac);
  mac.maps[""] = "Apple didn't send the map";
  await page.goto("/trips/1/parts");
  await expect(page.getByText("Apple didn't send the map")).toBeVisible();
  mac.maps[""] = { pins: [{ x: 100, y: 100, parts: [1], count: 1, lent: 0 }], nowhere: [2, 3] };
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Not on the map, because nothing says where: Palace and Harbor.")).toBeVisible();
});

test("a trip without places has no map, and says how suggestions were found", async ({ page, mac }) => {
  mac.splitting = { state: "done", error: "" };
  mac.places = false;
  mac.parts = [{ id: 1, name: "" }];
  mac.guesses = new Map([[1, 1]]);
  mac.about.set(1, { why: "time" });
  mac.clocks = [{ camera: "TEST CAM", minutes: 90 }];
  await page.goto("/trips/1/parts");
  await expect(page.getByText(/Nothing says where this was/)).toBeVisible();
  await expect(page.getByText("The clock of TEST CAM looks 1 h 30 min behind.")).toBeVisible();
  await expect(page.getByText("Drawing the map")).toBeHidden();
  await expect(page.getByText(/Map from Apple/)).toBeHidden();
});

for (const [ask, answer, words] of [
  ["its own place", { minutes: null, pins: [{ x: 200, y: 150, parts: [], count: 1, lent: 0 }] }, "Where this photo was taken."],
  ["a borrowed one", { minutes: 6, pins: [{ x: 200, y: 150, parts: [], count: 1, lent: 1 }] }, /doesn't say where it was taken. The ring is where something else was taken 6 minutes apart/],
  ["none", { map: null }, /nothing else from around then does either/],
  ["maps still off", { map: null, off: true }, /find the parts of the trip first/],
] as const) {
  test(`a photo on the map with ${ask}`, async ({ page, mac }) => {
    mac.change(1, { place: true });
    mac.maps["photo=1"] = answer as Partial<import("../lib/api").MapAnswer>;
    await page.goto("/trips/1/grid");
    await page.getByRole("button", { name: /P1\.jpg/ }).click();
    await page.getByRole("button", { name: "Where it was" }).click();
    await expect(page.getByRole("dialog").getByText(words)).toBeVisible();
    await page.getByRole("button", { name: "Done" }).click();
    await expect(page.getByRole("dialog", { name: "P1.jpg" })).toBeVisible();
  });
}

test("only the owner can see where a photo was", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  mac.change(1, { place: true });
  await page.goto("/trips/1/grid");
  await page.getByRole("button", { name: /P1\.jpg/ }).click();
  await expect(page.getByRole("dialog", { name: "P1.jpg" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Where it/ })).toBeHidden();
});
