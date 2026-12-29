import { expect, test } from "vitest";
import { enlarged, inside, SPOT, spotName, startOf, subjectOf } from "@/lib/loupe";

const photo = { w: 6000, h: 4000 };

test("the loupe stays inside the photo", () => {
  expect(inside(photo, { x: 0.5, y: 0.5 })).toEqual({ x: 0.5, y: 0.5 });
  expect(inside(photo, { x: 0, y: 2 })).toEqual({ x: SPOT / 2, y: 1 - (SPOT * 6000) / 2 / 4000 });
  // A panorama is thinner than the loupe is wide.
  expect(inside({ w: 6000, h: 500 }, { x: 0.5, y: 0.1 }).y).toBe(0.5);
});

test("the spot is in the middle of the circle, and the square around it fills it", () => {
  const spot = { x: 0.4, y: 0.6 };
  const { width, height, left, top } = enlarged(photo, spot, 120);
  expect(left + spot.x * width).toBeCloseTo(60);
  expect(top + spot.y * height).toBeCloseTo(60);
  expect(SPOT * width).toBeCloseTo(120);
});

test("spots are named in thousandths", () => {
  expect(spotName(photo, { x: 0.41234, y: 0.36 })).toBe("spot-412-360");
  expect(subjectOf({ face: [0.4, 0.4, 0.1, 0.2] })).toEqual({ x: 0.45, y: 0.5 });
});

test("a set starts on the subject of its first shot, moved inside the photo", () => {
  const shot = (face: number[] | null) => ({ w: 6000, h: 4000, face }) as Parameters<typeof startOf>[0][number];
  expect(startOf([shot([0.4, 0.4, 0.1, 0.2]), shot(null)])).toEqual({ x: 0.45, y: 0.5 });
  expect(startOf([shot([0, 0, 0.02, 0.02])])).toEqual({ x: 0.06, y: 0.09 });
});
