import { expect, test } from "./mac";

test("turning assistants on says what leaves the Mac, and shows how to connect one", async ({ page, mac }) => {
  await page.goto("/people");
  await page.getByRole("link", { name: "Assistants" }).click();
  await expect(page.getByText("The photos an assistant looks at go to the AI service it uses")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Connect an assistant" })).toBeHidden();
  await page.getByRole("button", { name: "Turn on" }).click();
  await expect(page.getByText("Assistants are on.")).toBeVisible();
  await expect(page.getByLabel("Setup for Claude Code")).toContainText("claude mcp add --scope user trip-sorter -- /opt/homebrew/bin/uv --directory '/Trip Sorter/mcp-server' run server.py");
  await page.getByRole("button", { name: "Claude Desktop" }).click();
  await expect(page.getByLabel("Setup for Claude Desktop")).toContainText('"mcpServers"');
  await page.getByRole("button", { name: "Devin" }).click();
  await expect(page.getByLabel("Setup for Devin")).toContainText("devin mcp add");
  await page.getByRole("button", { name: "Turn off" }).click();
  await expect(page.getByRole("button", { name: "Turn on" })).toBeVisible();
  expect(mac.sent("assistant")).toEqual([{ action: "on" }, { action: "off" }]);
});

test("changes are a second step, and can be stopped at once", async ({ page, mac }) => {
  mac.assistants.on = true;
  await page.goto("/assistants");
  await page.getByRole("button", { name: "Allow changes" }).click();
  const dialog = page.getByRole("dialog", { name: "Let assistants change things?" });
  await expect(dialog.getByText("They can never empty the Trash")).toBeVisible();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  expect(mac.sent("assistant")).toEqual([]);
  await page.getByRole("button", { name: "Allow changes" }).click();
  await dialog.getByRole("button", { name: "Allow changes" }).click();
  await page.getByRole("button", { name: "Stop changes" }).click();
  await expect(page.getByRole("button", { name: "Allow changes" })).toBeVisible();
  expect(mac.sent("assistant")).toEqual([
    { action: "changes", allowed: true },
    { action: "changes", allowed: false },
  ]);
});

test("the owner sees what they changed and undoes it", async ({ page, mac }) => {
  const trip = { id: 1, name: "Test trip" };
  mac.assistants.log = [
    { id: 2, kind: "turn", trip, at: "2026-05-01T10:00:00", count: 3, undone: false, can_undo: true },
    { id: 1, kind: "parts", trip, at: "2026-05-01T09:00:00", count: 4, undone: false, can_undo: false, action: "put", into: "Sintra" },
  ];
  await page.goto("/assistants");
  await expect(page.getByRole("link", { name: /Put 4 items in Sintra/ })).toHaveAttribute("href", "/trips/1/parts");
  await expect(page.getByRole("button", { name: /^Undo/ })).toHaveCount(1);
  await page.getByRole("button", { name: "Undo: Turned or checked 3 photos" }).click();
  await expect(page.getByText("1 photo changed since, so it was left alone.")).toBeVisible();
  await expect(page.getByText(/undone/)).toBeVisible();
  expect(mac.sent("assistant")).toEqual([{ action: "undo", change: 2 }]);
});

test("only the owner can let assistants in", async ({ page, mac }) => {
  mac.me = { id: 2, name: "Alex", role: "voter" };
  await page.goto("/assistants");
  await expect(page.getByText("Only the trip owner can let assistants in.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Turn on" })).toHaveCount(0);
});
