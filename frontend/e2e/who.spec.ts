import { card, expect, test } from "./mac";

test("people are found on request, named, corrected and used as a filter", async ({ page, mac }) => {
  await page.goto("/trips/1");
  await page.getByRole("link", { name: /People in photos/ }).click();
  await expect(page.getByText("It all happens on this Mac.")).toBeVisible();
  await page.getByRole("button", { name: "Find people" }).click();
  await expect(page.getByText("2 of 6")).toBeVisible();
  mac.found = [
    { id: 7, name: "", of: [1, 2, 3] },
    { id: 8, name: "", of: [4, 5, 6] },
  ];
  mac.finding = { state: "done", done: 6, total: 6, error: "" };
  await expect(page.getByRole("heading", { name: "Who is this?" })).toBeVisible();
  await expect(page.getByText("People seen from behind or far away won't be found")).toBeVisible();
  await page
    .getByRole("textbox", { name: "Name" })
    .or(page.getByRole("combobox", { name: "Name" }))
    .first()
    .fill("Ana");
  await page.getByRole("button", { name: "Save" }).first().click();
  await expect(page.getByRole("button", { name: "Ana 3 photos" })).toBeVisible();

  await page.getByRole("button", { name: "Ana 3 photos" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Face 3" }).click();
  await dialog.getByRole("button", { name: "Take out 1" }).click();
  await expect(dialog.getByRole("button", { name: /^Face/ })).toHaveCount(2);
  await dialog.getByLabel("The same person as").selectOption({ label: "Not named, 3 photos" });
  await expect(dialog).toBeHidden();
  expect(mac.requests.map((r) => r.body)).toEqual([{ action: "find" }, { action: "name", who: 7, name: "Ana" }, { action: "remove", faces: [3] }, { action: "merge", who: 7, into: 8 }]);
});

test("two groups that may be one person are joined only when the owner says so", async ({ page, mac }) => {
  mac.finding = { state: "done", done: 6, total: 6, error: "" };
  mac.found = [
    { id: 7, name: "Ana", of: [1, 2, 3] },
    { id: 8, name: "", of: [4, 5], maybe: 7 },
  ];
  await page.goto("/trips/1/who");
  await expect(page.getByText("Is this also Ana?")).toBeVisible();
  expect(mac.requests).toEqual([]);
  await page.getByRole("button", { name: "Same person" }).click();
  await expect(page.getByRole("button", { name: "Ana 5 photos" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Who is this?" })).toBeHidden();
  expect(mac.requests.map((r) => r.body)).toEqual([{ action: "merge", who: 8, into: 7 }]);
});

test("a group can be given to anyone who has a name, also when nobody is suggested", async ({ page, mac }) => {
  mac.finding = { state: "done", done: 6, total: 6, error: "" };
  mac.found = [
    { id: 7, name: "Ana", of: [1, 2] },
    { id: 8, name: "Luis", of: [3] },
    { id: 9, name: "", of: [4, 5] },
  ];
  await page.goto("/trips/1/who");
  const choose = page.getByRole("button", { name: "Choose someone you named" });
  await choose.click();
  const dialog = page.getByRole("dialog", { name: "Who is this?" });
  await expect(dialog.getByRole("listitem")).toHaveCount(2);
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toBeHidden();
  expect(mac.requests).toEqual([]);
  await choose.click();
  await dialog.getByRole("button", { name: "Luis 1 photo" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("button", { name: "Luis 3 photos" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Who is this?" })).toBeHidden();
  expect(mac.requests.map((r) => r.body)).toEqual([{ action: "merge", who: 9, into: 8 }]);
});

test("the filter by person works in Sort and in the grid, for everyone", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  mac.found = [{ id: 7, name: "Ana", of: [2, 5] }];
  for (const id of [2, 5]) mac.change(id, { who: [7] });
  await page.goto("/trips/1/sort");
  await page.getByRole("button", { name: "Filters" }).click();
  await page.getByLabel(/^Ana/).check();
  await expect(card(page)).toHaveAttribute("data-id", "2");
  await expect(page.getByText("People seen from behind or far away aren't found.")).toBeVisible();
  expect(new URL(page.url()).search).toBe("?who=7");
  await page.goto("/trips/1/grid?who=7");
  await expect(page.getByText("2 items", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Remove Ana" }).click();
  await expect(page.getByText("6 items", { exact: true })).toBeVisible();
  expect(mac.requests).toEqual([]);
});

test("finding people holds nothing else up, and all of it can be deleted", async ({ page, mac }) => {
  mac.change(1, { votes: { 1: "album" } });
  mac.finding = { state: "running", done: 1, total: 6, error: "" };
  mac.found = [{ id: 7, name: "Ana", of: [2, 5] }];
  mac.jobs = [{ id: 1, kind: "faces", state: "running", done: 1, total: 6, message: "", error: "", result: {} }];
  await page.goto("/trips/1/finish");
  await expect(page.getByRole("button", { name: "Finish trip" })).toBeEnabled();
  await page.goto("/trips/1/who");
  await page.getByRole("button", { name: "Delete all face data" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
  await expect(page.getByRole("button", { name: "Find people" })).toBeVisible();
  await expect(page.getByText("Ana")).toBeHidden();
});

test("a long name leaves everything on the smallest phone's screen", async ({ page, mac }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  mac.finding = { state: "done", done: 6, total: 6, error: "" };
  mac.found = [
    { id: 7, name: "Bartholomew Fitzgerald-Montgomery", of: [1, 2, 3] },
    { id: 8, name: "", of: [4, 5], maybe: 7 },
  ];
  await page.goto("/trips/1/who");
  const same = page.getByRole("button", { name: "Same person" });
  await expect(same).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  const question = (await page.getByText("Is this also Bartholomew").boundingBox())!;
  expect((await same.boundingBox())!.y).toBeGreaterThanOrEqual(question.y + question.height);
});
