import { expect, test } from "./mac";

const lookOver = "[data-testid=look]";

test("a look is tried on, held away and used for the trip", async ({ page, mac }) => {
  mac.addLook({ name: "Meadow" });
  for (let i = 0; i < 8; i++) mac.addLook({ takes: "srgb" });
  mac.addLook({ name: "Background Mist medium" });
  await page.goto("/trips/1");
  await page.getByRole("link", { name: /^Look/ }).click();
  const looks = page.getByRole("radiogroup", { name: "Look" });
  await expect(looks.getByRole("radio", { name: "No look" })).toBeChecked();
  await expect(page.getByRole("button", { name: "The trip has no look" })).toBeDisabled();

  await looks.getByRole("radio", { name: "Meadow" }).click();
  // Looks that start the same can be told apart.
  expect(await looks.getByRole("radio", { name: "Background Mist medium" }).locator("span").evaluate((e) => e.scrollWidth <= e.clientWidth)).toBe(true);
  // Many looks scroll in their own row and never make the page wider.
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
  await expect(page.getByText("without HDR, motion or a Live Photo's video")).toBeVisible();
  await expect(page.locator(lookOver)).toHaveCSS("opacity", "1");
  await page.getByRole("button", { name: "70%" }).click();
  await expect(page.locator(lookOver)).toHaveCSS("opacity", "0.7");

  // Pressed and held, the photo shows without it.
  const box = (await page.getByRole("button", { name: /^Hold to see/ }).boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await expect(page.locator(lookOver)).toHaveCSS("opacity", "0");
  await page.mouse.up();
  await expect(page.locator(lookOver)).toHaveCSS("opacity", "0.7");
  await page.getByRole("button", { name: /^Hold to see/ }).focus();
  await page.keyboard.down(" ");
  await expect(page.locator(lookOver)).toHaveCSS("opacity", "0");
  await page.keyboard.up(" ");
  expect(mac.requests).toEqual([]);

  await page.getByRole("button", { name: "Use it for the trip" }).click();
  await expect(page.getByRole("button", { name: "The trip has Meadow, 70%" })).toBeDisabled();
  expect(mac.requests).toEqual([{ path: "trips/1/look", body: { look: 1, strength: 70 } }]);
  await page.goto("/trips/1");
  await expect(page.getByRole("link", { name: "Look Meadow, 70%" })).toBeVisible();
});

test("one photo gets another look, or none, and goes back to the trip's", async ({ page, mac }) => {
  mac.addLook({ name: "Meadow" });
  mac.addLook({ name: "Sun" });
  mac.look = { id: 1, strength: 100 };
  await page.goto("/trips/1/grid?photo=2");
  await page.getByRole("button", { name: "Look", exact: true }).click();
  await expect(page.getByRole("radio", { name: "Like the trip" })).toBeChecked();
  // The controls stay on screen, whatever its size.
  await page.getByRole("radio", { name: "Sun" }).click();
  await expect(page.getByRole("button", { name: "Use this look" })).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByRole("button", { name: "Use this look" }).click();
  await expect(page.getByRole("dialog").getByText("2 of 6")).toBeVisible();
  await page.getByRole("button", { name: "Look", exact: true }).click();
  await expect(page.getByRole("radio", { name: "Sun" })).toBeChecked();
  await page.getByRole("radio", { name: "Like the trip" }).click();
  await page.getByRole("button", { name: "Use what the trip has" }).click();
  await expect(page.getByRole("dialog").getByText("2 of 6")).toBeVisible();
  expect(mac.requests.map((r) => r.body)).toEqual([
    { look: 2, strength: 100, ids: [2], follow: false },
    { look: null, strength: 100, ids: [2], follow: true },
  ]);
});

test("the photo stays where it is, whatever look is tried", async ({ page, mac }) => {
  mac.addLook({ name: "Meadow" });
  mac.addLook({ name: "Haze", takes: "applelog" });
  mac.addLook({ name: "Mist", takes: "adobe" });
  mac.look = { id: 1, strength: 70 };
  for (const [width, height] of [
    [390, 780],
    [320, 568],
    [734, 343],
    [568, 320],
    [1280, 800],
  ]) {
    await page.setViewportSize({ width, height });
    for (const several of [false, true]) {
      await page.goto(several ? "/trips/1/grid" : "/trips/1/grid?photo=2");
      if (several) {
        await page.getByRole("button", { name: "Select" }).click();
        for (const file of ["P1.jpg", "P3.jpg"]) await page.getByRole("button", { name: `Photo ${file}` }).click();
      }
      await page.getByRole("button", { name: "Look", exact: true }).click();
      const seen = [];
      for (const name of ["Like the trip", "No look", "Meadow", "Haze", "Mist"]) {
        await page.getByRole("radio", { name }).click();
        await expect(page.getByRole("radio", { name })).toBeChecked();
        seen.push(await page.getByRole("button", { name: "Hold to see the photo without the look" }).boundingBox());
        await expect(page.getByRole("button", { name: /^Use / })).toBeInViewport({ ratio: 1 });
      }
      expect(new Set(seen.map((box) => JSON.stringify(box))).size, `${width} wide, ${several ? "two photos" : "one"}`).toBe(1);
      expect(seen[0]!.height).toBeGreaterThan(height / 5);
    }
  }
});

test("a selection gets a look, and one that can't go on it says why", async ({ page, mac }) => {
  mac.addLook({ name: "Meadow" });
  mac.addLook({ name: "Haze", takes: "applelog" });
  await page.goto("/trips/1/grid");
  await page.getByRole("button", { name: "Select" }).click();
  await page.getByRole("button", { name: /Photo P1.jpg/ }).click();
  await page.getByRole("button", { name: /Photo P3.jpg/ }).click();
  await page.getByRole("button", { name: "Look", exact: true }).click();
  await page.getByRole("radio", { name: "Haze" }).click();
  await expect(page.getByText("This look only works on Apple Log video, and this is a photo.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Use this look" })).toBeDisabled();
  await page.getByRole("radio", { name: "Meadow" }).click();
  await page.getByRole("button", { name: "Use this look" }).click();
  await expect(page.getByRole("dialog")).toBeHidden();
  expect(mac.requests.at(-1)?.body).toEqual({ look: 1, strength: 100, ids: [1, 3], follow: false });
});

test("looks are in the Mac's order, and stay where they are until the list is opened again", async ({ page, mac }) => {
  mac.looks = [];
  for (const name of ["Ash", "Birch", "Cedar"]) mac.addLook({ name });
  const names = () => page.getByRole("radiogroup", { name: "Look" }).getByRole("radio").allTextContents();
  await page.goto("/trips/1/look");
  await expect.poll(names).toEqual(["No look", "Ash", "Birch", "Cedar"]);
  await page.getByRole("radio", { name: "Cedar" }).click();
  // The Mac says it's the most used from now on.
  mac.looks = [mac.looks[2], mac.looks[0], mac.looks[1]];
  await page.getByRole("button", { name: "Use it for the trip" }).click();
  await expect(page.getByText("The trip has Cedar")).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: "Look_" }).first()).toContainText("Cedar");
  expect(await names()).toEqual(["No look", "Ash", "Birch", "Cedar"]);
  await page.reload();
  await expect.poll(names).toEqual(["No look", "Cedar", "Ash", "Birch"]);
});

test("looks are added, explained, renamed and removed", async ({ page, mac }) => {
  mac.nearby = [{ path: "/w/Lab/Hill.cube", file: "Hill.cube", folder: "Videos/Lab" }];
  mac.addLook({ name: "Warm", takes: "", said: "" });
  await page.goto("/trips/1/look");
  await page.getByRole("radio", { name: "Warm" }).click();
  await expect(page.getByText("Say what this look is made for first.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Use it for the trip" })).toBeDisabled();
  const warm = page.getByRole("listitem", { name: "Warm" });
  await expect(warm.getByText("The file doesn't say clearly")).toBeVisible();
  await warm.getByLabel("Made for").selectOption({ label: "sRGB" });
  await expect(page.getByRole("button", { name: "Use it for the trip" })).toBeEnabled();

  await page.getByRole("button", { name: "Add Hill.cube" }).click();
  await expect(page.getByRole("radio", { name: "Hill" })).toBeChecked();
  await expect(page.getByText("Found near your trips")).toBeHidden();

  await warm.getByRole("button", { name: "Rename" }).click();
  await page.getByRole("textbox", { name: "Name" }).fill("Golden");
  await page.getByRole("dialog").getByRole("button", { name: "Rename" }).click();
  await page.getByRole("listitem", { name: "Golden" }).getByRole("button", { name: "Remove" }).click();
  await expect(page.getByText("The file it came from isn't touched")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Remove" }).click();
  await expect(page.getByRole("listitem", { name: "Golden" })).toBeHidden();
  expect(mac.requests.map((r) => r.body.action)).toEqual(["takes", "add", "name", "remove"]);
});

test("a Lightroom preset shows once Photoshop has put it on", async ({ page, mac }) => {
  mac.addLook({ name: "Mist", file: "Mist.xmp", takes: "adobe", said: "", size: "Lightroom preset" });
  mac.addLook({ name: "Lines", file: "Lines.xmp", takes: "adobelens", said: "", size: "Lightroom preset" });
  for (const id of [1, 2, 3]) mac.change(id, { file: `P${id}.NEF`, votes: { 1: "album" } });
  mac.photoshop = "Something is open in Photoshop. Save and close it there, then try again.";
  await page.goto("/trips/1/grid?photo=2");
  await page.getByRole("button", { name: "Look", exact: true }).click();
  await page.getByRole("radio", { name: "Mist" }).click();
  await expect(page.getByText("Photoshop is putting it on")).toBeVisible();
  await expect(page.locator(lookOver)).toHaveCount(0);
  await expect(page.getByText("Save and close it there")).toBeVisible();
  // Until then its small picture is the photo as it is, and not a broken one.
  await expect(page.getByRole("radio", { name: "Mist" }).locator("img")).toHaveAttribute("src", /look-0-small/);
  mac.photoshop = "";
  await page.getByRole("radio", { name: "Mist" }).focus();
  await page.getByRole("button", { name: "Try again" }).evaluate((b: HTMLElement) => b.click());
  await expect(page.locator(lookOver)).toHaveCSS("opacity", "1");
  await expect(page.getByRole("radio", { name: "Mist" })).toBeFocused();
  await expect(page.getByRole("radio", { name: "Mist" }).locator("img")).toHaveAttribute("src", /look-1-small/);
  await page.getByRole("button", { name: "70%" }).click();
  await expect(page.locator(lookOver)).toHaveCSS("opacity", "0.7");
  expect(mac.requests).toEqual(Array(2).fill({ path: "media/2/develop", body: { look: 1 } }));

  // One that corrects the lens is all or nothing.
  await page.getByRole("radio", { name: "Lines" }).click();
  await expect(page.getByRole("slider", { name: "Strength" })).toBeDisabled();
  await expect(page.locator(lookOver)).toHaveCSS("opacity", "1");
  await page.getByRole("button", { name: "Use this look" }).click();
  await expect(page.getByRole("dialog").getByText("2 of 6")).toBeVisible();
  expect(mac.requests.at(-1)?.body).toEqual({ look: 2, strength: 100, ids: [2], follow: false });

  await page.goto("/trips/1/finish");
  await expect(page.getByText("First Photoshop puts a preset on one photo, which takes about a minute.")).toBeVisible();
});

test("a preset for people says when there's nobody, and going through photos only asks for the last", async ({ page, mac }) => {
  mac.addLook({ name: "Mist", takes: "adobe" });
  mac.look = { id: 1, strength: 100 };
  for (const m of mac.items) mac.change(m.id, { file: `P${m.id}.NEF` });
  for (const m of mac.items) mac.nobody.add(m.id);
  await page.goto("/trips/1/look");
  await expect(page.getByText("No person was found. This look works around one, so the photo stays as it is")).toBeVisible();
  await expect(page.locator(lookOver)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Hold to see the photo without the look" })).toBeDisabled();
  expect(mac.requests.length).toBe(1);
  const next = page.getByRole("button", { name: "Try it on the next one" });
  const little = page.getByRole("radio", { name: "Mist" }).locator("img");
  await expect(little).toHaveAttribute("src", /look-1-small/);
  for (let i = 0; i < 3; i++) await next.click();
  await expect.poll(() => mac.requests.length).toBe(2);
  await expect(little).toHaveAttribute("src", /look-1-small.*made/);
  await expect(page.getByText("puts Lightroom presets on RAW photos from a Nikon")).toBeVisible();
  await expect(page.getByRole("listitem", { name: "Mist" }).getByLabel("Made for")).toHaveCount(0);
});

test("a look changed after finishing shows the folders as out of date", async ({ page, mac }) => {
  mac.addLook({ name: "Meadow" });
  for (const id of [1, 2, 3]) mac.change(id, { votes: { 1: "album" }, made: ["album", 1, null, ""] });
  mac.trip.finished = true;
  await page.goto("/trips/1/finish");
  await expect(page.getByText("The folders are out of date")).toBeHidden();
  await page.goto("/trips/1/look");
  await page.getByRole("radio", { name: "Meadow" }).click();
  await page.getByRole("button", { name: "Use it for the trip" }).click();
  await expect(page.getByRole("button", { name: "The trip has Meadow, 100%" })).toBeVisible();
  await page.goto("/trips/1/finish");
  await expect(page.getByText("3 items changed since you finished")).toBeVisible();
});

test("only the owner sees looks", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  await page.goto("/trips/1/grid?photo=2");
  await expect(page.getByText("2 of 6")).toBeVisible();
  await expect(page.getByRole("button", { name: "Look", exact: true })).toBeHidden();
  await page.goto("/trips/1/look");
  await expect(page.getByText("Only the trip owner chooses looks.")).toBeVisible();
});

test("before is one press away, and a trip without a look has only one way to have none", async ({ page, mac }) => {
  mac.addLook({ name: "Meadow" });
  await page.goto("/trips/1/grid?photo=2");
  await page.getByRole("button", { name: "Look", exact: true }).click();
  await expect(page.getByRole("radio", { name: "No look" })).toBeChecked();
  await expect(page.getByRole("radio", { name: "Like the trip" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Before" })).toHaveCount(0);
  await page.getByRole("radio", { name: "Meadow" }).click();
  const before = page.getByRole("button", { name: "Before" });
  await before.click();
  await expect(before).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Without the look")).toBeVisible();
  await before.click();
  await expect(page.getByText("Without the look")).toBeHidden();
  // Choosing one shows it.
  await before.click();
  await page.getByRole("radio", { name: "Meadow" }).click();
  await expect(before).toHaveAttribute("aria-pressed", "false");
});

test("without any looks it says what they are, and adding one leads back to the photos", async ({ page }) => {
  await page.goto("/trips/1/grid?photo=2");
  await page.getByRole("button", { name: "Look", exact: true }).click();
  await expect(page.getByRole("heading", { name: "No looks yet" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Use/ })).toHaveCount(0);
  await page.getByRole("link", { name: "Add a look" }).click();
  await expect(page).toHaveURL(/look\?from=grid$/);
  await page.getByRole("link", { name: /Back to the grid|grid/ }).first().click();
  await expect(page).toHaveURL(/trips\/1\/grid$/);
});
