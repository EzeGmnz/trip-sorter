import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { endSpin, settleSpin, spin, spinOf, turnedScale } from "@/lib/turns";
import { make } from "./make";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

it("adds up presses against the photo as it was before the first", () => {
  spin([make(1)], 1);
  spin([make(1, { v: 2, w: 3000, h: 4000 })], 1);
  spin([make(1, { v: 2 })], 3);
  expect(spinOf(1)).toMatchObject({ turns: 1, pending: 3, item: { v: 1, w: 4000 } });
  settleSpin([1], 1, true);
  settleSpin([1], 1, true);
  settleSpin([1], 3, true);
  // It stays turned until the new preview takes over.
  expect(spinOf(1)).toMatchObject({ turns: 1, pending: 0 });
  endSpin(1);
  expect(spinOf(1)).toBeUndefined();
});

it("turns back only what failed", () => {
  spin([make(2)], 1);
  spin([make(2)], 3);
  settleSpin([2], 1, false);
  expect(spinOf(2)?.turns).toBe(-1);
  settleSpin([2], 3, false);
  expect(spinOf(2)?.turns).toBe(0);
  vi.runAllTimers();
  expect(spinOf(2)).toBeUndefined();
});

it("doesn't wait forever for a preview", () => {
  spin([make(3)], 1);
  settleSpin([3], 1, true);
  vi.advanceTimersByTime(9000);
  expect(spinOf(3)).toBeUndefined();
});

it("fits a turned photo to the same room", () => {
  // A 3:2 photo fills the width of a square, and its height once it's on its side.
  expect(turnedScale({ w: 3, h: 2 }, { w: 100, h: 100 }, 1)).toBeCloseTo(1);
  expect(turnedScale({ w: 3, h: 2 }, { w: 300, h: 600 }, 1)).toBeCloseTo(1.5);
  expect(turnedScale({ w: 3, h: 2 }, { w: 300, h: 600 }, 2)).toBe(1);
});
