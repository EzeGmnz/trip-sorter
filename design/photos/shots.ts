/** An invented trip: six days on an island that doesn't exist. */
export type Shot = {
  name: string;
  scene: number;
  seed: number;
  /** Day of the trip, and minutes since midnight. */
  at: [day: number, minute: number];
  part: string | null;
  /** Shots of the same moment share a set. */
  set?: string;
  tall?: boolean;
  /** Light, from dawn (0) over noon (0.35) to dusk (1). */
  tod?: number;
  cx?: number;
  cy?: number;
  zoom?: number;
  /** 0 is Alba, 1 is Teo and 2 is both. */
  who?: number;
  /** 2 is a face up close, 1 is lights out of focus. */
  look?: number;
  blur?: number;
};
const LAKE = 0, CLIFFS = 1, HILLS = 2, VOLCANO = 3, FLOWERS = 4, STREET = 5, LUNCH = 6, NIGHT = 7, STARS = 8;
export const sizeOf = ({ tall }: Pick<Shot, "tall">) => (tall ? { w: 1080, h: 1440 } : { w: 1536, h: 1024 });

type Look = Omit<Shot, "name" | "at" | "part" | "set">;
const day = (n: number, part: string | null, start: string, looks: (Look | [string, ...Look[]])[]): Shot[] => {
  const [h, m] = start.split(":").map(Number);
  let minute = h * 60 + m;
  let i = 0;
  return looks.flatMap((look) => {
    const [set, ...shots] = Array.isArray(look) ? look : [undefined, look];
    minute += 11 + ((i * 7) % 23);
    return shots.map((s) => ({ name: `d${n}-${part?.[0].toLowerCase() ?? "x"}${String(++i).padStart(2, "0")}`, at: [n, minute] as [number, number], part, set, ...s }));
  });
};
const burst = (set: string, look: Look, changes: Partial<Look>[]): [string, ...Look[]] => [set, ...changes.map((c) => ({ ...look, ...c }))];

export const SHOTS: Shot[] = [
  ...day(1, "Old town", "16:10", [
    { scene: STREET, seed: 1, tod: 0.6 },
    { scene: STREET, seed: 2, tod: 0.62, tall: true, zoom: 1.25, cx: -0.12 },
    burst("door", { scene: STREET, seed: 6, tod: 0.7, tall: true, zoom: 1.5 }, [{ cx: 0 }, { cx: 0.08, cy: 0.03, zoom: 1.6 }, { cx: -0.05, cy: -0.02, blur: 5 }]),
    { scene: LUNCH, seed: 3, tod: 0.5 },
    { scene: NIGHT, seed: 2 },
    { scene: NIGHT, seed: 5, look: 1, tall: true },
    { scene: NIGHT, seed: 7, zoom: 1.4, cy: 0.05 },
  ]),
  ...day(2, "Crater lake", "9:05", [
    { scene: HILLS, seed: 1, tod: 0.08 },
    { scene: LAKE, seed: 1, tod: 0.3 },
    burst("lake", { scene: LAKE, seed: 2, tod: 0.62, who: 2 }, [{}, { cx: 0.12, cy: 0.05 }, { cx: -0.1, zoom: 1.12 }, { cx: 0.05, blur: 4 }]),
    { scene: LAKE, seed: 4, tod: 0.4, tall: true },
    { scene: LAKE, seed: 7, tod: 0.45, who: 1, look: 2 },
    burst("alba", { scene: LAKE, seed: 3, tod: 0.5, who: 0, look: 2, tall: true }, [{}, { cx: 0.12, zoom: 1.12 }, { cx: -0.12, cy: 0.1 }]),
    { scene: LAKE, seed: 6, tod: 0.7 },
    { scene: LUNCH, seed: 8, tall: true, zoom: 1.1 },
    { scene: HILLS, seed: 4, tod: 0.75, tall: true },
  ]),
  ...day(3, "North coast", "10:20", [
    { scene: CLIFFS, seed: 1, tod: 0.4 },
    burst("cliffs", { scene: CLIFFS, seed: 2, tod: 0.45 }, [{}, { cx: 0.1, cy: 0.04 }, { cx: -0.12, zoom: 1.15 }]),
    { scene: CLIFFS, seed: 4, tod: 0.5, tall: true },
    { scene: CLIFFS, seed: 3, tod: 0.62, who: 2, look: 2 },
    { scene: CLIFFS, seed: 9, tod: 0.55, who: 0 },
    { scene: CLIFFS, seed: 6, tod: 0.72 },
    { scene: LUNCH, seed: 5 },
    { scene: CLIFFS, seed: 8, tod: 0.93, tall: true },
  ]),
  ...day(4, "Black mountain", "17:30", [
    { scene: VOLCANO, seed: 1, tod: 0.62 },
    { scene: VOLCANO, seed: 5, tod: 0.8, who: 1, tall: true },
    burst("peak", { scene: VOLCANO, seed: 3, tod: 0.9 }, [{}, { cx: 0.1, zoom: 1.2 }, { cx: -0.14, cy: 0.03 }]),
    { scene: VOLCANO, seed: 7, tod: 0.95, who: 2 },
    { scene: VOLCANO, seed: 2, tod: 0.97, tall: true },
    { scene: STARS, seed: 1 },
    burst("stars", { scene: STARS, seed: 2, tall: true }, [{}, { cx: 0.12 }]),
  ]),
  ...day(5, "Flower road", "8:40", [
    { scene: HILLS, seed: 6, tod: 0.05 },
    burst("blue", { scene: FLOWERS, seed: 1 }, [{}, { cx: 0.12, cy: 0.06 }, { zoom: 1.25, cx: -0.1 }]),
    { scene: FLOWERS, seed: 2, tall: true },
    { scene: HILLS, seed: 9, tod: 0.35 },
    { scene: HILLS, seed: 1, tod: 0.55, who: 0, tall: true },
    { scene: FLOWERS, seed: 5, tall: true, zoom: 1.3 },
    { scene: LAKE, seed: 9, tod: 0.86 },
  ]),
  ...day(6, null, "9:15", [
    { scene: STREET, seed: 4, tod: 0.3 },
    { scene: STREET, seed: 9, tod: 0.35, tall: true, zoom: 1.3, cx: 0.4 },
    { scene: LUNCH, seed: 2, tod: 0.3 },
    { scene: VOLCANO, seed: 6, tod: 0.35 },
  ]),
];

/** Covers for the other trips in the list. */
export const COVERS: Shot[] = [
  { name: "c-norway", scene: HILLS, seed: 13, tod: 0.92 },
  { name: "c-coast", scene: CLIFFS, seed: 14, tod: 0.9 },
  { name: "c-town", scene: NIGHT, seed: 11, zoom: 1.2 },
].map((s) => ({ at: [0, 0], part: null, ...s }));
