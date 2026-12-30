import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { ALL, asTrim, CORNERS, fitted, moved, resized, sameTrim, shaped, wholeSize, type Box, type Size } from "@/lib/trim";

/** What the Mac does with the same boxes. */
const examples = JSON.parse(readFileSync(new URL("../../backend/media/tests/trims.json", import.meta.url), "utf8")) as { size: Size; box: Box; angle: number; fitted: Box }[];
const SIZE: Size = [6000, 4000];
const close = (a: number[], b: number[], digits = 3) => a.forEach((v, i) => expect(v, `${a} is ${b}`).toBeCloseTo(b[i], digits));
/** Nothing outside: the Mac wouldn't make it smaller. */
const good = (box: Box, angle: number, size: Size) => {
  expect(Math.min(box[0], box[1], 1 - box[0] - box[2], 1 - box[1] - box[3])).toBeGreaterThan(-1e-4);
  close(fitted(box, angle, size), box, 2);
};

it("fits a box in a turned photo like the Mac does", () => {
  for (const e of examples) close(fitted(e.box, e.angle, e.size), e.fitted, 4);
});

it("moves a box as far as there's photo, and slides along an edge", () => {
  close(moved([0.2, 0.2, 0.5, 0.5], 0.1, -0.1, 0, SIZE), [0.3, 0.1, 0.5, 0.5]);
  close(moved([0.2, 0.2, 0.5, 0.5], 0.9, 0.1, 0, SIZE), [0.5, 0.3, 0.5, 0.5]);
  for (const angle of [-12, 3, 20]) for (const [x, y] of [[1, 0], [-1, 1], [0.1, -1]]) good(moved(fitted([0.3, 0.3, 0.4, 0.4], angle, SIZE), x, y, angle, SIZE), angle, SIZE);
});

it("moves one corner while the opposite one stays", () => {
  close(resized([0.2, 0.2, 0.5, 0.5], "se", 0.1, 0.2, undefined, 0, SIZE), [0.2, 0.2, 0.6, 0.7]);
  close(resized([0.2, 0.2, 0.5, 0.5], "nw", 0.1, 0.2, undefined, 0, SIZE), [0.3, 0.4, 0.4, 0.3]);
  // Never smaller than a tenth, and never turned inside out.
  close(resized([0.2, 0.2, 0.5, 0.5], "se", -2, -2, undefined, 0, SIZE), [0.2, 0.2, 0.1, 0.1]);
  for (const corner of CORNERS)
    for (const angle of [0, 8]) {
      const box = resized(shaped(ALL, 0.8, angle, SIZE), corner, corner.endsWith("w") ? 0.1 : -0.1, 0, 0.8, angle, SIZE);
      expect((box[2] * SIZE[0]) / (box[3] * SIZE[1])).toBeCloseTo(0.8, 2);
      good(box, angle, SIZE);
    }
});

it("makes the largest box of a shape", () => {
  for (const ratio of [0.8, 1, 9 / 16, 16 / 9, 1.5])
    for (const size of [SIZE, [4000, 6000] as Size]) {
      const box = shaped(ALL, ratio, 0, size);
      expect((box[2] * size[0]) / (box[3] * size[1])).toBeCloseTo(ratio, 2);
      expect(Math.max(box[2], box[3])).toBeCloseTo(1, 3);
      good(box, 0, size);
    }
});

it("knows when all of a photo stays, and how large that is", () => {
  expect(asTrim(0, ALL)).toBeNull();
  expect(asTrim(1.5, ALL)).toEqual({ angle: 1.5, box: ALL });
  expect(sameTrim(null, asTrim(0, ALL))).toBe(true);
  expect(sameTrim({ angle: 1, box: ALL }, null)).toBe(false);
  expect(wholeSize(3000, 2000, { angle: 0, box: [0.5, 0, 0.5, 0.5] })).toEqual([6000, 4000]);
});
