import { expect, test, type Mac } from "./mac";

/** A phone with photos 1 to 3, an hour apart, and a camera with 4 to 6 ten minutes after each, by a clock that's two hours behind. */
const two = (mac: Mac) => {
  [1, 2, 3].forEach((id) => mac.change(id, { taken: `2026-04-30T2${id}:00:00` }));
  [4, 5, 6].forEach((id) => mac.change(id, { taken: `2026-04-30T${id + 15}:10:05` }));
  mac.items.sort((a, b) => (a.taken! < b.taken! ? -1 : 1));
  mac.cameras = [
    { name: "Phone 1", ids: [1, 2, 3] },
    { name: "Camera X", ids: [4, 5, 6] },
  ];
};

test("two photos of the same moment say how far off a clock was", async ({ page, mac }) => {
  two(mac);
  await page.goto("/trips/1");
  await page.getByRole("link", { name: "Camera clock Fix one that was wrong" }).click();
  await page.getByRole("radio", { name: /^Camera X/ }).click();
  await expect(page.getByRole("button", { name: "Nothing to change" })).toBeDisabled();
  await page.getByRole("button", { name: "This camera. Choose a photo" }).click();
  await page.getByRole("dialog").getByRole("button", { name: /, 19:10$/ }).click();
  await page.getByRole("button", { name: "Another camera. Choose a photo" }).click();
  await page.getByRole("dialog").getByRole("button", { name: /, 21:00$/ }).click();
  await expect(page.getByText("They were taken 1 h 49 min 55 s later than the camera says.")).toBeVisible();
  // The next one of the other camera.
  await page.getByRole("button", { name: "Another camera, the one after" }).click();
  await expect(page.getByText("They were taken 2 h 49 min 55 s later than the camera says.")).toBeVisible();
  await expect(page.getByText("becomes").locator("..").first()).toHaveText(/30 Apr 19:10 becomes .*30 Apr 22:00$/);
  await expect(page.getByRole("list", { name: "How they follow each other" }).getByRole("listitem")).toHaveText(["21:00", "22:00", "22:00", "23:00", "23:00", "00:00"]);
  expect(mac.sent("trips/1/clocks")).toEqual([]);

  await page.getByRole("button", { name: "Change 3 items" }).click();
  await expect(page.getByRole("button", { name: "Saved" })).toBeDisabled();
  await expect(page.getByRole("radio", { name: "Camera X 3 items, 2 h 49 min 55 s later" })).toBeChecked();
  expect(mac.sent("trips/1/clocks")).toEqual([{ photo: 4, seconds: 10195, since: null, until: null }]);

  // It's off again, and everything is where it was.
  await page.getByRole("button", { name: "Use the camera's time again" }).click();
  await expect(page.getByRole("button", { name: "Nothing to change" })).toBeDisabled();
  expect(mac.sent("trips/1/clocks").at(-1)).toEqual({ photo: 4, seconds: null, since: null, until: null });
  expect(mac.items.find((m) => m.id === 4)).toMatchObject({ shift: 0, taken: "2026-04-30T19:10:05.000" });
});

test("a time zone, by hand, and only from a day on", async ({ page, mac }) => {
  two(mac);
  mac.change(6, { taken: "2026-05-01T21:10:05" });
  await page.goto("/trips/1/clock?photo=5");
  await expect(page.getByRole("radio", { name: /^Camera X/ })).toBeChecked();
  await page.getByRole("button", { name: "Time zone" }).click();
  await page.getByRole("button", { name: "One hour later" }).click();
  await page.getByRole("button", { name: "One hour later" }).click();
  await expect(page.getByRole("button", { name: "Change 3 items" })).toBeEnabled();
  await page.getByRole("button", { name: "By hand" }).click();
  await expect(page.getByLabel("Hours")).toHaveValue("2");
  await page.getByLabel("Minutes").fill("30");
  await page.getByLabel("Days").fill("1");
  await page.getByRole("button", { name: "It was ahead" }).click();
  await expect(page.getByText("They were taken 1 day 2 h 30 min earlier than the camera says.")).toBeVisible();
  await page.getByRole("button", { name: "From a day on" }).click();
  await page.getByLabel("The day the camera says").fill("2026-05-01");
  await page.getByRole("button", { name: "Change 1 item" }).click();
  await expect(page.getByRole("button", { name: "Saved" })).toBeDisabled();
  expect(mac.sent("trips/1/clocks")).toEqual([{ photo: 4, seconds: -95400, since: "2026-05-01", until: null }]);
});

test("a clock that looks wrong is only a hint", async ({ page, mac }) => {
  two(mac);
  mac.cameras[1].hint = { seconds: 7200 };
  await page.goto("/trips/1");
  await page.getByRole("link", { name: "Camera clock Camera X looks 2 h behind" }).click();
  await page.getByRole("button", { name: "Try 2 h later" }).click();
  await expect(page.getByRole("button", { name: "Change 3 items" })).toBeEnabled();
  expect(mac.sent("trips/1/clocks")).toEqual([]);
  await page.getByRole("button", { name: "It was right", exact: true }).click();
  await expect(page.getByRole("button", { name: "It was right", exact: true })).toHaveCount(0);
  await expect(page.getByRole("radio", { name: "Camera X 3 items, its clock was right" })).toBeChecked();
  expect(mac.sent("trips/1/clocks")).toEqual([{ photo: 4, seconds: 0, since: null, until: null }]);
  await page.getByRole("link", { name: "Back to trip" }).click();
  await expect(page.getByRole("link", { name: "Camera clock Fix one that was wrong" })).toBeVisible();
});

test("a photo says what its camera said, and the folders have to be made again", async ({ page, mac }) => {
  two(mac);
  mac.trip.finished = true;
  mac.change(4, { votes: { 1: "album" }, made: ["album", 1, null, "", 0], taken: "2026-04-30T21:10:05", shift: 7200 });
  mac.cameras[1].seconds = 7200;
  await page.goto("/trips/1/grid?photo=4");
  const photo = page.getByRole("dialog");
  await expect(photo.getByText("Its camera said 19:10.")).toBeVisible();
  await photo.getByRole("link", { name: "Wrong time" }).click();
  await expect(page.getByText("1 copy in the folders still has the old time.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Finish again" })).toHaveAttribute("href", "/trips/1/finish");
  await expect(page.getByRole("link", { name: "Back to photo" })).toHaveAttribute("href", "/trips/1/grid?photo=4");
});

test("only the owner sees any of it", async ({ page, mac }) => {
  two(mac);
  mac.me = { id: 2, name: "Alex", role: "voter" };
  await page.goto("/trips/1");
  await expect(page.getByRole("link", { name: /^Take it with you/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /^Camera clock/ })).toHaveCount(0);
  await page.goto("/trips/1/clock");
  await expect(page.getByText("Only the trip owner can put a camera's clock right.")).toBeVisible();
  expect(mac.sent("trips/1/clocks")).toEqual([]);
});
