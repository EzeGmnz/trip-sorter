import { expect, test } from "./mac";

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
