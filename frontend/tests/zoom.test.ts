import { describe, expect, it } from "vitest";
import { fit, place, usefulPan, zoomScale } from "@/lib/zoom";

const stage = { w: 400, h: 600 };
const photo = { w: 4000, h: 6000, face: [0.4, 0.2, 0.05, 0.05] as [number, number, number, number] };
const still = { x: 0, y: 0 };

describe("zoom", () => {
  it("puts the subject in the middle", () => {
    const scale = zoomScale(photo, stage);
    const at = place(photo, stage, scale, still);
    expect(at.x + 0.425 * at.w).toBeCloseTo(200);
    expect(at.y + 0.225 * at.h).toBeCloseTo(300);
  });

  it("goes closer than the fitted view, but not past actual size", () => {
    const fitted = fit(photo, stage).w / photo.w;
    expect(zoomScale(photo, stage)).toBeGreaterThanOrEqual(fitted * 3);
    expect(zoomScale(photo, stage)).toBeLessThanOrEqual(1);
    expect(zoomScale({ ...photo, face: null }, stage)).toBeCloseTo(fitted * 3);
  });

  it("never pans past an edge, and responds at once when dragged back", () => {
    const at = place(photo, stage, 0.5, { x: 99999, y: -99999 });
    expect([at.x, at.y]).toEqual([0, 600 - 3000]);
    const pan = usefulPan(photo, stage, 0.5, { x: 99999, y: 0 });
    expect(place(photo, stage, 0.5, { x: pan.x - 10, y: 0 }).x).toBeCloseTo(-10);
  });
});
