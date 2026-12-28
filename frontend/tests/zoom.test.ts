import { describe, expect, it } from "vitest";
import { CLOSE, closeZoom, panBy, place, settle, WHOLE, zoomAt } from "@/lib/zoom";

const stage = { w: 400, h: 600 };
const photo = { w: 4000, h: 6000, face: [0.4, 0.2, 0.05, 0.05] as [number, number, number, number] };

describe("zoom", () => {
  it("fits the whole photo", () => {
    expect(place(photo, stage, WHOLE)).toEqual({ w: 400, h: 600, x: 0, y: 0 });
    expect(place({ w: 6000, h: 4000, face: null }, stage, WHOLE).y).toBeCloseTo((600 - 400 / 1.5) / 2);
  });

  it("goes close on the subject, but not past actual size", () => {
    const at = place(photo, stage, CLOSE);
    expect(at.x + 0.425 * at.w).toBeCloseTo(200);
    expect(at.y + 0.225 * at.h).toBeCloseTo(300);
    expect(closeZoom(photo, stage)).toBeGreaterThanOrEqual(3);
    expect(place({ w: 800, h: 1200, face: photo.face }, stage, CLOSE).w).toBe(800);
    expect(closeZoom({ ...photo, face: null }, stage)).toBe(3);
  });

  it("never pans past an edge, and responds at once when dragged back", () => {
    const edge = panBy(photo, stage, { z: 5, x: 0, y: 0 }, { x: 99999, y: -99999 });
    const at = place(photo, stage, edge);
    expect([at.x, at.y]).toEqual([0, 600 - 3000]);
    expect(place(photo, stage, panBy(photo, stage, edge, { x: -10, y: 0 })).x).toBeCloseTo(-10);
  });

  it("keeps the spot under the fingers while pinching", () => {
    const from = { x: 100, y: 200 };
    const to = { x: 130, y: 220 };
    const before = settle(photo, stage, { z: 3, x: 0, y: 0 });
    const a = place(photo, stage, before);
    const b = place(photo, stage, zoomAt(photo, stage, before, from, to, 1.5));
    expect((to.x - b.x) / b.w).toBeCloseTo((from.x - a.x) / a.w);
    expect((to.y - b.y) / b.h).toBeCloseTo((from.y - a.y) / a.h);
    expect(b.w).toBeCloseTo(a.w * 1.5);
  });

  it("stays between the whole photo and actual size", () => {
    const middle = { x: 200, y: 300 };
    expect(zoomAt(photo, stage, WHOLE, middle, middle, 0.2).z).toBe(1);
    expect(place(photo, stage, zoomAt(photo, stage, WHOLE, middle, middle, 500)).w).toBeCloseTo(4000);
  });

  it("shows compared shots at the same size", () => {
    const wide = { w: 6000, h: 4000, face: null };
    const scale = (p: typeof wide, w: number) => w / p.w;
    expect(scale(wide, place(wide, stage, CLOSE, photo).w)).toBeCloseTo(place(photo, stage, CLOSE).w / photo.w);
  });
});
