import { describe, expect, it } from "vitest";
import { decide, reach, speedOf } from "@/lib/swipe";

const stage = { w: 390, h: 640 };
const still = { x: 0, y: 0 };

describe("swipe decision", () => {
  it("maps each direction to its choice once the drag is long enough", () => {
    expect(decide({ x: 120, y: 5 }, still, stage)).toBe("album");
    expect(decide({ x: -120, y: 5 }, still, stage)).toBe("reject");
    expect(decide({ x: 5, y: -140 }, still, stage)).toBe("share");
    expect(decide({ x: 5, y: 140 }, still, stage)).toBe("maybe");
  });

  it("springs back from a short, slow drag", () => {
    expect(decide({ x: reach(stage.w) - 1, y: 0 }, still, stage)).toBeNull();
    expect(decide({ x: 0, y: -60 }, { x: 0, y: -0.2 }, stage)).toBeNull();
  });

  it("accepts a short flick, but not a twitch", () => {
    expect(decide({ x: 40, y: 0 }, { x: 0.9, y: 0 }, stage)).toBe("album");
    expect(decide({ x: 0, y: -40 }, { x: 0, y: -0.9 }, stage)).toBe("share");
    expect(decide({ x: 10, y: 0 }, { x: 2, y: 0 }, stage)).toBeNull();
  });

  it("treats a flick back toward the start as a change of mind", () => {
    expect(decide({ x: 200, y: 0 }, { x: -1, y: 0 }, stage)).toBeNull();
  });

  it("doesn't guess between two choices on a diagonal", () => {
    expect(decide({ x: 150, y: -150 }, still, stage)).toBeNull();
    expect(decide({ x: 150, y: -140 }, { x: 1, y: -1 }, stage)).toBeNull();
    expect(decide({ x: 160, y: -90 }, still, stage)).toBe("album");
    expect(decide({ x: 60, y: -170 }, still, stage)).toBe("share");
  });

  it("ignores speed from before a pause", () => {
    const samples = [0, 10, 20].map((t) => ({ x: t * 2, y: 0, t }));
    expect(speedOf(samples, 25).x).toBeGreaterThan(1);
    expect(speedOf(samples, 300)).toEqual(still);
  });
});
