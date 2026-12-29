import { count } from "./format";

/** One line of what assistants changed. Which of the names it has depends on what it was. */
export type AssistantChange = {
  id: number;
  kind: "suggest" | "parts" | "turn" | "import" | "stop" | "finish" | "undo";
  trip: { id: number; name: string };
  at: string;
  count: number;
  undone: boolean;
  can_undo: boolean;
  action?: "name" | "merge" | "remove" | "put" | "take";
  name?: string;
  into?: string;
  source?: string;
};
/** What starts the MCP server. */
export type Setup = { command: string; args: string[]; env: Record<string, string> };
export type AssistantSettings = {
  on: boolean;
  /** They may also change things, not only look and suggest. */
  changes: boolean;
  setup: Setup | null;
  log: AssistantChange[];
  /** Lines that aren't shown, because there are too many. */
  older: number;
};

const NAME = "trip-sorter";

/** As one word for the shell, whatever is in it. */
export const quoted = (word: string) => (/^[\w@%+=:,./-]+$/.test(word) ? word : `'${word.replaceAll("'", `'\\''`)}'`);

// The name comes before -e, which takes everything after it.
const command = (program: string, scope: string, { command, args, env }: Setup) =>
  [program, "mcp", "add", scope, "user", NAME, ...Object.entries(env).flatMap(([key, value]) => ["-e", quoted(`${key}=${value}`)]), "--", ...[command, ...args].map(quoted)].join(" ");

/** Programs that can connect, with what to do and what to copy. */
export const PROGRAMS = {
  code: { name: "Claude Code", how: "Run this in Terminal on this Mac.", text: (setup: Setup) => command("claude", "--scope", setup) },
  desktop: {
    name: "Claude Desktop",
    how: "In Claude, open Settings, Developer, Edit Config. Put this in the file, then quit Claude and open it again. If the file already has other servers, only add the trip-sorter part to them.",
    text: ({ command, args, env }: Setup) => JSON.stringify({ mcpServers: { [NAME]: { command, args, ...(Object.keys(env).length && { env }) } } }, null, 2),
  },
  devin: { name: "Devin", how: "Run this in Terminal on this Mac.", text: (setup: Setup) => command("devin", "-s", setup) },
};
export type Program = keyof typeof PROGRAMS;

const items = (n: number) => count(n, "item");

/** What a line of the log says. */
export function describeChange({ kind, action, count: n, name, into, source }: AssistantChange): string {
  if (kind === "suggest") return `Suggested choices for ${items(n)}`;
  if (kind === "turn") return `Turned or checked ${count(n, "photo")}`;
  if (kind === "import") return `Imported again from ${source}`;
  if (kind === "stop") return `Stopped importing from ${source}`;
  if (kind === "finish") return "Made the folders";
  if (kind === "undo") return "Undid the folders";
  if (action === "name") return name ? `Renamed the part ${name} to ${into}` : `Named a part ${into}`;
  if (action === "merge") return name ? `Merged the part ${name} into ${into || "another one"}` : `Merged a part into ${into || "another one"}`;
  if (action === "remove") return name ? `Removed the part ${name}` : "Removed a part without a name";
  if (action === "put") return `Put ${items(n)} in ${into || "a part"}`;
  return `Took ${items(n)} out of a part`;
}

/** Where the owner can look at what changed, or correct it. */
export const placeOf = ({ kind, trip }: AssistantChange) => `/trips/${trip.id}${{ suggest: "", turn: "/grid", import: "/add", stop: "/add", parts: "/parts", finish: "/finish", undo: "/finish" }[kind]}`;
