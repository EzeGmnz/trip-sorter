import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { expect, it } from "vitest";

/** GUIDE.md names buttons in **bold** and quotes the app in _this_. Someone follows it with real photos, so both have to be what the app says. */
const root = path.join(import.meta.dirname, "../..");
const read = (file: string) => readFileSync(path.join(root, file), "utf8");
const within = (folder: string, ends: RegExp) => readdirSync(path.join(root, folder), { recursive: true, encoding: "utf8" }).filter((f) => ends.test(f) && !/tests|migrations/.test(f)).map((f) => read(path.join(folder, f)));

const pages = [...within("frontend/app", /\.tsx?$/), ...within("frontend/components", /\.tsx?$/), ...within("frontend/lib", /\.ts$/)]
  // Without comments. The one in "image/*" doesn't begin any.
  .map((code) => code.replace(/(?<!\w)\/\*[\s\S]*?\*\/|^\s*\/\/.*$/gm, "").replaceAll("&apos;", "'"))
  .join("\n");
const all = [pages, ...within("backend/media", /\.py$/), read("start.command")].join("\n");

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
/** All of what's between two tags or quotes, or the words before a name that's filled in. */
const isLabel = (name: string) => new RegExp(`(^|[>"'\`}])\\s*${escape(name)}\\s*([<"'\`{]|$)`, "m").test(pages);

// Tells apart what the guide itself stresses, which is only this.
const OWN = /^(Bold|This can't be undone.*)$/;
const guide = read("GUIDE.md").replace(/`[^`]*`/g, "").replace(/\s*\n>? */g, " ");
const buttons = [...new Set([...guide.matchAll(/\*\*(.+?)\*\*/g)].map((m) => m[1]))].filter((name) => !OWN.test(name));
const says = [...new Set([...guide.matchAll(/(?<!\w)_(.+?)_(?!\w)/g)].map((m) => m[1]))].filter((text) => text !== "Slanted");

it.each(buttons)("has the button %s", (name) => expect(isLabel(name)).toBe(true));
it.each(says)("says %s", (text) => expect(all.includes(text)).toBe(true));

it("would notice one that's gone", () => {
  expect(buttons.length).toBeGreaterThan(20);
  expect(says.length).toBeGreaterThan(8);
  expect(["Finish the holiday", "Archive the trip", "Move rejects"].filter(isLabel)).toEqual([]);
});
