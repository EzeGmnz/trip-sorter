import { expect, test } from "./mac";

test.beforeEach(({ mac }) => {
  mac.signedIn = false;
});

test("a new device is sent to pairing and signs in with a typed code", async ({ page, mac }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/pair$/);
  const code = page.getByLabel("Code", { exact: true });
  await code.fill("zzzz-zzzz");
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByText("That code is wrong or has expired. Ask for a new one.")).toBeVisible();
  await code.fill(" abcd-23 45");
  await expect(code).toHaveValue("ABCD2345");
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByRole("link", { name: /Test trip/ })).toBeVisible();
  expect(mac.sent("pair")).toEqual([{ code: "ZZZZZZZZ" }, { code: "ABCD2345" }]);
});

test("a link with a code signs in by itself and doesn't keep the code", async ({ page, mac }) => {
  await page.goto("/pair?code=abcd2345");
  await expect(page.getByRole("link", { name: /Test trip/ })).toBeVisible();
  expect(mac.sent("pair")).toEqual([{ code: "ABCD2345" }]);
  await page.goBack().catch(() => {});
  expect(page.url()).not.toContain("code=");
});

test("a used link shows why it didn't work and drops the code", async ({ page }) => {
  await page.goto("/pair?code=WRNG2345");
  await expect(page.getByText("That code is wrong or has expired. Ask for a new one.")).toBeVisible();
  await expect(page).toHaveURL(/\/pair$/);
});

test("says so when the Mac can't be reached", async ({ page, mac }) => {
  mac.signedIn = true;
  mac.offline = true;
  await page.goto("/");
  await expect(page.getByText("Can't reach your Mac. Check that it's awake and on the same Wi-Fi.")).toBeVisible();
  mac.offline = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("link", { name: /Test trip/ })).toBeVisible();
});
