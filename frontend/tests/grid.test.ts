import { expect, it } from "vitest";
import { neighbor } from "@/lib/grid";

// Three columns: day one has 5 tiles, day two 2, day three 4.
//  0 1 2
//  3 4
//  5 6
//  7 8 9
//  10
const go = (from: number, key: string) => neighbor([5, 2, 4], from, `Arrow${key}`, 3);

it("moves between tiles across uneven days", () => {
  expect([go(0, "Right"), go(4, "Right"), go(10, "Right"), go(0, "Left"), go(5, "Left")]).toEqual([1, 5, 10, 0, 4]);
  expect([go(0, "Down"), go(2, "Down"), go(4, "Down"), go(6, "Down"), go(9, "Down"), go(10, "Down")]).toEqual([3, 4, 6, 8, 10, 10]);
  expect([go(10, "Up"), go(9, "Up"), go(6, "Up"), go(3, "Up"), go(1, "Up")]).toEqual([7, 6, 4, 0, 1]);
});
