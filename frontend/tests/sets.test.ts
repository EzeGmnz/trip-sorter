import { expect, it } from "vitest";
import { reseat } from "@/lib/sets";

it("changes nothing while every set is still there", () => {
  expect(reseat([1, 2, 3], 1, [1, 2, 3], [2, 3])).toBeNull();
});

it("keeps someone's place when photos are added and sets are put together again", () => {
  // Set 2 gained a photo and became 9. Set 1 was settled here, and stays reachable.
  expect(reseat([1, 2, 3], 1, [1, 9, 3], [9, 3])).toEqual({ list: [1, 9, 3], at: 1 });
  // New sets join in order, and the one on screen stays.
  expect(reseat([1, 2, 3], 1, [7, 1, 2, 3, 8], [7, 2, 3, 8])).toEqual({ list: [7, 1, 2, 3, 8], at: 2 });
});

it("goes to a new set when the list was already done", () => {
  expect(reseat([1, 2], 2, [1, 5, 2], [5])).toEqual({ list: [1, 5, 2], at: 1 });
  expect(reseat([1, 2], 2, [1], [])).toEqual({ list: [1], at: 1 });
});
