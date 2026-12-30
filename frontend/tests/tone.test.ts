import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { AS_IT_IS, changes, CURVES, levels, sameTone, toneId, type Curve, type Tone } from "@/lib/tone";

/** What the Mac makes copies with. */
const examples = JSON.parse(readFileSync(new URL("../../backend/media/tests/tones.json", import.meta.url), "utf8")) as { tone: Tone; levels: number[] }[];

it("shows the same as the copies get", () => {
  expect(new Set(examples.map((e) => e.tone.curve))).toEqual(new Set(Object.keys(CURVES)));
  for (const { tone, levels: made } of examples) {
    const mine = levels(tone);
    expect(mine).toHaveLength(256);
    made.forEach((v, i) => expect(mine[i * 17], JSON.stringify(tone)).toBeCloseTo(v, 4));
  }
});

it("gives each tone a name of its own", () => {
  const some = [-5, 0, 5].flatMap((brightness) => [-5, 0, 5].flatMap((contrast) => (Object.keys(CURVES) as Curve[]).map((curve) => toneId({ brightness, contrast, curve }))));
  expect(new Set(some).size).toBe(some.length);
  for (const id of some) expect(id).toMatch(/^[a-z0-9-]+$/);
});

it("knows what changes nothing", () => {
  expect(changes(null)).toBe(false);
  expect(changes(AS_IT_IS)).toBe(false);
  expect(changes({ ...AS_IT_IS, curve: "soft" })).toBe(true);
  expect(sameTone(null, AS_IT_IS)).toBe(true);
  expect(sameTone({ ...AS_IT_IS, contrast: 3 }, AS_IT_IS)).toBe(false);
});
