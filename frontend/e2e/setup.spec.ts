import { expect, test } from "./mac";

test("a folder can be used in place, and a camera is copied", async ({ page, mac }) => {
  await page.goto("/trips/1/add");
  await page.getByRole("button", { name: "Choose a folder", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: /Use where they are, never moved/ }).click();
  await expect(page.getByText("Added 4 items. Left out 1 exact copy.")).toBeVisible();
  await page.getByRole("button", { name: "Look for a camera or card" }).click();
  await page.getByRole("button", { name: "Import from Test camera" }).click();
  await expect.poll(() => mac.sent("trips/1/import")).toEqual([
    { kind: "folder", location: "/Pictures/Spring", managed: false },
    { kind: "camera", location: "cam-1", label: "Test camera" },
  ]);
});

test("adding a person shows a code, a link and a QR code", async ({ page, mac }) => {
  await page.goto("/people");
  await page.getByLabel("Add a person").fill("Alex");
  await page.getByRole("button", { name: "Get a code" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("ABCD 2345")).toBeVisible();
  await expect(dialog.getByRole("link")).toHaveAttribute("href", "http://192.168.1.5:3000/pair?code=ABCD2345");
  await expect(dialog.getByRole("img", { name: "QR code with the link" })).toBeVisible();
  expect(mac.sent("people")).toEqual([{ name: "Alex" }]);
});

test("files that were left out say why", async ({ page, mac }) => {
  const reason = "It's a document, not a photo or a video";
  mac.sources[0].problems = [
    { file: "P9.jpg", problem: "It's cut off" },
    { file: "notes.txt", problem: reason, left: true },
    { file: "30 more", problem: reason, left: true, more: 30 },
  ];
  await page.goto("/trips/1/add");
  await expect(page.getByText("1 file had a problem")).toBeVisible();
  await expect(page.getByText(reason).first()).toBeHidden();
  await page.getByText("31 files left out").click();
  await expect(page.getByText(`notes.txt: ${reason}`)).toBeVisible();
  await expect(page.getByText("P9.jpg")).toBeHidden();
});
