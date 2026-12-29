// The invented trip as the app would see it, on top of the fake backend the end-to-end tests use.
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import type { Page } from "@playwright/test";
import type { Choice, Item, TripRow } from "../frontend/lib/api";
import { Mac } from "../frontend/e2e/mac";
import type { Color } from "../frontend/lib/color";
import COLORS from "./photos/colors.json";
import { SHOTS, sizeOf, type Shot } from "./photos/shots";

const photos = process.env.PHOTOS ?? "/tmp/ts-design/photos";
export const NAME = "Azores, September";
export const PARTS = ["Old town", "Crater lake", "North coast", "Black mountain", "Flower road"];
const ROUNDS = 6;
/** The same on every run. */
const chance = (n: number) => {
  const x = Math.sin(n * 91.7) * 43758.5453;
  return x - Math.floor(x);
};

type Entry = Shot & { file: string; group: number | null; round: number };
/** Every photo of the trip in the order it was taken. */
export const ENTRIES: Entry[] = [1, 2, 3, 4, 5, 6].flatMap((day) => {
  const own = SHOTS.filter((s) => s.at[0] === day);
  const sets = [...new Set(own.map((s) => s.set).filter((s) => !!s))];
  return Array.from({ length: ROUNDS }, (_, round) => own.map((s, i) => ({ s, i, round })))
    .flat()
    // Bursts stay together in the first round. After that they're shots of their own.
    .map(({ s, i, round }) => ({ s, round, minute: s.at[1] + round * 4 + (round && chance(i * 7 + round) * 300) }))
    .sort((a, b) => a.minute - b.minute || a.s.name.localeCompare(b.s.name))
    .map(({ s, round, minute }) => ({ ...s, round, at: [day, Math.round(minute)] as [number, number], file: round ? `${s.name}~${round}` : s.name, group: round || !s.set ? null : day * 10 + sets.indexOf(s.set) }));
});

const clock = (minute: number, second: number) => [Math.floor(minute / 60) % 24, minute % 60, second].map((n) => String(n).padStart(2, "0")).join(":");
export const idOf = (name: string) => ENTRIES.findIndex((e) => e.file === name) + 1;

export type Progress = "none" | "half" | "all";
export class Trip extends Mac {
  trips: TripRow[] | null = null;
  /** Addresses that never answer, and ones that fail. */
  stuck: RegExp | null = null;
  failing: RegExp | null = null;

  constructor(progress: Progress = "half") {
    super(0);
    this.trip.name = NAME;
    this.sources = [
      { id: 1, kind: "card", label: "Camera card", managed: true, count: 214, problems: [] },
      { id: 2, kind: "folder", label: "Phone", managed: false, count: 104, problems: [] },
    ];
    this.items = ENTRIES.map((e, i): Item => {
      const { w, h } = sizeOf(e);
      const sorted = progress === "all" || (progress === "half" && i < 187);
      const luck = chance(i + 3);
      const choice: Choice = luck < 0.42 ? "reject" : luck < 0.8 ? "album" : luck < 0.92 ? "share" : "maybe";
      const theirs: Choice = chance(i + 400) < 0.72 ? choice : chance(i + 500) < 0.5 ? "album" : "reject";
      return this.item(i + 1, {
        file: `${i % 3 ? "DSC" : "IMG"}_${String(2101 + i)}.${i % 3 ? "NEF" : "JPG"}`,
        taken: `2026-09-${String(4 + e.at[0]).padStart(2, "0")}T${clock(Math.min(e.at[1], 1435), (i * 13) % 60)}`,
        w: w * 4,
        h: h * 4,
        group: e.group,
        color: (COLORS as Record<string, number[]>)[e.name] as Color,
        place: true,
        soft: !!e.blur,
        sharp: e.blur ? 0.02 : 0.1 + chance(i + 60) * 0.3,
        faces: e.look === 2 ? 1 : 0,
        face: e.look === 2 && !e.round ? [0.38, 0.28, 0.24, 0.26] : null,
        source: i % 3 ? 1 : 2,
        votes: sorted ? { 1: choice, ...(chance(i + 900) < 0.8 && { 2: theirs }) } : i < 230 ? { 2: theirs } : {},
      });
    });
    for (const e of ENTRIES) if (e.group !== null) this.groups[e.group] = progress === "all" || (progress === "half" && e.group < 31);
  }

  withParts() {
    this.parts = PARTS.map((name, i) => ({ id: i + 1, name }));
    ENTRIES.forEach((e, i) => (this.items[i].part = e.part ? PARTS.indexOf(e.part) + 1 : null));
    this.splitting = { state: "done", error: "" };
    return this;
  }

  withPeople(named = true) {
    const of = (who: number[]) => ENTRIES.flatMap((e, i) => (e.who !== undefined && who.includes(e.who) ? [i + 1] : []));
    this.found = [
      { id: 1, name: named ? "Alba" : "", of: [...of([0]), ...of([2])] },
      { id: 2, name: named ? "Teo" : "", of: [...of([1]), ...of([2])] },
      { id: 3, name: "", of: ENTRIES.flatMap((e, i) => (e.name === "d2-c11" ? [i + 1] : [])) },
    ];
    if (named) for (const m of this.items) m.who = this.found.filter((p) => p.name && p.of.includes(m.id)).map((p) => p.id);
    this.finding = { state: "done", done: 318, total: 318, error: "" };
    return this;
  }

  async connect(page: Page) {
    await super.connect(page);
    const jpeg = (name: string) => ({ contentType: "image/jpeg", body: readFileSync(join(photos, `${name}.jpg`)) });
    await page.route(/\/files\//, (route) => {
      const [, , id, name] = new URL(route.request().url()).pathname.split("/");
      if (name === "play" || this.broken.has(Number(id))) return route.fulfill({ status: 404 });
      const cover = { 901: "c-norway", 902: "c-coast", 903: "c-town" }[id];
      const file = cover ?? ENTRIES[Number(id) - 1].file;
      const small = `small/${file}`;
      return route.fulfill(jpeg(name === "thumb" && existsSync(join(photos, `${small}.jpg`)) ? small : file));
    });
    const faces = ["d2-c09", "d2-c08", "d3-n06", "d2-c10", "d2-c11"];
    await page.route(/\/api\/faces\/\d+/, (route) => {
      const e = ENTRIES[Number(new URL(route.request().url()).pathname.split("/")[3]) - 1];
      return route.fulfill(jpeg(`face-${faces.includes(e.name) ? e.name : e.who === 1 ? "d2-c08" : "d2-c10"}`));
    });
    await page.route(/\/api\/trips$/, (route) => (this.trips && route.request().method() === "GET" ? route.fulfill({ json: { trips: this.trips } }) : route.fallback()));
    await page.route(/\/api\//, (route) => {
      const { pathname } = new URL(route.request().url());
      if (this.stuck?.test(pathname)) return;
      return this.failing?.test(pathname) ? route.fulfill({ status: 500, json: { error: "The Mac couldn't read the trip's database." } }) : route.fallback();
    });
  }
}

const cover = (id: number, name: string): TripRow["cover"] => ({ id, v: 1, w: 6000, h: 4000, o: 1, face: null, faces: 0, soft: false, guessed: false, unsure: false, frame: null, color: (COLORS as Record<string, number[]>)[name] as Color });
export const LIST: TripRow[] = [
  { id: 1, name: NAME, total: ENTRIES.length, left: 149, cover: cover(idOf("d4-b03"), "d4-b03"), finished: false },
  { id: 2, name: "Norway, July", total: 1107, left: 0, cover: cover(901, "c-norway"), finished: true },
  { id: 3, name: "Cape weekend", total: 142, left: 0, cover: cover(902, "c-coast"), finished: true },
  { id: 4, name: "New Year at the harbour", total: 86, left: 86, cover: cover(903, "c-town"), finished: false },
];
