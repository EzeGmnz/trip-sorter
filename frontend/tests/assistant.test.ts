import { expect, it } from "vitest";
import { describeChange, placeOf, PROGRAMS, quoted, type AssistantChange, type Setup } from "@/lib/assistant";

const setup: Setup = { command: "/opt/homebrew/bin/uv", args: ["--directory", "/Users/sam/Trip Sorter/mcp-server", "run", "server.py"], env: {} };
const change = (changes: Partial<AssistantChange>): AssistantChange => ({ id: 1, kind: "parts", trip: { id: 7, name: "Test" }, at: "2026-05-01T10:00:00", count: 2, undone: false, can_undo: false, ...changes });

it("quotes what the shell would split or run", () => {
  expect(quoted("/usr/bin/uv")).toBe("/usr/bin/uv");
  expect(quoted("/Trip Sorter")).toBe("'/Trip Sorter'");
  expect(quoted("a'b; rm $HOME")).toBe(`'a'\\''b; rm $HOME'`);
});

it("gives each program something ready to copy", () => {
  const rest = "-- /opt/homebrew/bin/uv --directory '/Users/sam/Trip Sorter/mcp-server' run server.py";
  expect(PROGRAMS.code.text(setup)).toBe(`claude mcp add --scope user trip-sorter ${rest}`);
  expect(PROGRAMS.devin.text(setup)).toBe(`devin mcp add -s user trip-sorter ${rest}`);
  expect(JSON.parse(PROGRAMS.desktop.text(setup))).toEqual({ mcpServers: { "trip-sorter": { command: setup.command, args: setup.args } } });
});

it("puts the name before the variables, which take everything after them", () => {
  const env = { SORTER_DATA: "/tmp/my data" };
  expect(PROGRAMS.code.text({ ...setup, env })).toContain("trip-sorter -e 'SORTER_DATA=/tmp/my data' -- /opt");
  expect(JSON.parse(PROGRAMS.desktop.text({ ...setup, env })).mcpServers["trip-sorter"].env).toEqual(env);
});

it("says what changed", () => {
  expect(describeChange(change({ action: "name", name: "", into: "Sintra" }))).toBe("Named a part Sintra");
  expect(describeChange(change({ action: "name", name: "Hills", into: "Sintra" }))).toBe("Renamed the part Hills to Sintra");
  expect(describeChange(change({ action: "put", into: "Beach", count: 1 }))).toBe("Put 1 item in Beach");
  expect(describeChange(change({ action: "merge", name: "Hills", into: "Sintra" }))).toBe("Merged the part Hills into Sintra");
  expect(describeChange(change({ kind: "suggest", count: 1200 }))).toBe("Suggested choices for 1,200 items");
  expect(describeChange(change({ kind: "stop", source: "Card" }))).toBe("Stopped importing from Card");
  expect(placeOf(change({ kind: "finish" }))).toBe("/trips/7/finish");
  expect(placeOf(change({ kind: "suggest" }))).toBe("/trips/7");
});
