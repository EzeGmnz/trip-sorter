import { expect, it } from "vitest";
import { neighbor, piecesOf, shapeOf, type Tile } from "@/lib/grid";

// Rows of photos in their own shapes. A new day starts after 4 and after 6.
//  0-------- 1---- 2--------
//  3---- 4--------
//  5-------- 6----
//  7---- 8---- 9---------- 10
const rows: [y: number, widths: number[]][] = [
  [0, [150, 75, 150]],
  [100.4, [75, 150]],
  [260, [150, 75]],
  [400, [75, 75, 200, 25]],
];
const tiles = rows.flatMap(([y, widths]) => widths.map((w, i): Tile => ({ x: widths.slice(0, i).reduce((a, b) => a + b, 0), y: y + i * 0.3, w })));
const go = (from: number, key: string) => neighbor(tiles, from, `Arrow${key}`);

it("moves along the photos, across rows and days", () => {
  expect([go(0, "Right"), go(4, "Right"), go(10, "Right"), go(0, "Left"), go(5, "Left")]).toEqual([1, 5, 10, 0, 4]);
});

it("goes up and down to the photo that's nearest, and stops at the ends", () => {
  expect([go(0, "Down"), go(1, "Down"), go(2, "Down"), go(3, "Down"), go(4, "Down"), go(6, "Down")]).toEqual([3, 4, 4, 5, 6, 9]);
  expect([go(9, "Up"), go(7, "Up"), go(6, "Up"), go(5, "Up"), go(4, "Up")]).toEqual([6, 5, 4, 3, 1]);
  expect([go(0, "Up"), go(2, "Up"), go(8, "Down"), go(10, "Down")]).toEqual([0, 2, 8, 10]);
});

it("keeps a photo's shape, within reason", () => {
  expect(shapeOf({ w: 6000, h: 4000, error: "" })).toBe(1.5);
  expect(shapeOf({ w: 12000, h: 2000, error: "" })).toBe(2.4);
  expect([shapeOf({ w: 0, h: 0, error: "" }), shapeOf({ w: 6000, h: 4000, error: "Damaged" })]).toEqual([1, 1]);
});

it("goes on one by one where the next row isn't drawn", () => {
  const drawn = tiles.map((tile, i) => (i > 2 && i < 7 ? tile : undefined));
  expect([neighbor(drawn, 3, "ArrowUp"), neighbor(drawn, 6, "ArrowDown"), neighbor(drawn, 3, "ArrowDown"), neighbor(drawn, 9, "ArrowDown")]).toEqual([2, 7, 5, 10]);
});

it("knows how high rows are before they're drawn", () => {
  // 100 px high at least, so 150 px wide: two fit in 400 with their gap, and grow until they fill it.
  // The last row isn't stretched, apart from the little that whatever fills it leaves.
  const [{ from, to, height }] = piecesOf([1.5, 1.5, 1.5], 400, 100);
  expect([from, to]).toEqual([0, 3]);
  expect(height).toBeCloseTo(397 / 3 + 3 + 100 + 247 / 1001.5, 5);
  // One that's wider than the screen is as wide as the screen.
  expect(piecesOf([2.4, 1], 390, 340)[0].height).toBeCloseTo(390 / 2.4 + 3 + 340 + 47 / 1001, 5);
  // A tall one with a row for itself doesn't fill it.
  expect(piecesOf([0.5, 1.5], 390, 250)[0]).toEqual({ from: 0, to: 1, height: 250 + 265 });
  expect(piecesOf([], 400, 100)).toEqual([]);
  expect(piecesOf([1.5], 0, 100)).toEqual([]);
});

it("splits many photos in pieces with whole rows and forgets none", () => {
  const shapes = Array.from({ length: 5000 }, (_, i) => [1.5, 0.667, 1.333, 2.4, 0.5625, 1][(i * 7 + (i >> 3)) % 6]);
  const pieces = piecesOf(shapes, 390, 128);
  expect([pieces[0].from, pieces.at(-1)!.to]).toEqual([0, 5000]);
  pieces.forEach((p, i) => {
    if (i) expect(p.from).toBe(pieces[i - 1].to);
    expect(p.height).toBeLessThan(480 + 390 / 0.5);
    if (i < pieces.length - 1) expect(p.height).toBeGreaterThanOrEqual(480);
  });
});
