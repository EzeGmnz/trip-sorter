import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { Box } from "@/lib/api";
import { asStories, cropPlace, framesOf, holds, joinPosts, joinStories, leavePost, leaveStory, linesOf, lost, moveCrop, moved, moveLine, spotOf, suggestions, swapped, type Layout, type Lines, type Place, type Shot, type Size, type Story } from "@/lib/share";
import { make } from "./make";

type Examples = {
  space: number;
  crops: { size: Size; target: Size; subject: Box | null; crop: Place | null; box: number[]; cut: boolean }[];
  frames: { layout: string; size: Size; gap: boolean; lines: Lines; frames: number[][] }[];
};
/** What the Mac works out for the files. */
const examples = JSON.parse(readFileSync(new URL("../../backend/media/tests/crops.json", import.meta.url), "utf8")) as Examples;

const STORY: Size = [900, 1600];
const FEED: Size = [400, 500];
const names = [...new Set(examples.frames.map((f) => f.layout))];
const layouts: Layout[] = names.map((key) => ({ key, ...examples.frames.find((f) => f.layout === key && !f.gap)!.lines }));
const known = { layouts, sizes: { feed: FEED, story: STORY, grid: [3, 4] as Size, covered: { top: 0, bottom: 0 }, seconds: 5, most: 20, closest: 5, space: 0.01, space_color: "#fff", least: 0.15 } };
const wide = (id: number): Shot => ({ id, size: [6000, 4000], subject: null });
const alone = (id: number): Story => ({ photos: [id], layout: "", lines: null, gap: true });

describe("where pictures go, compared with the Mac", () => {
  it("crops the same part", () => {
    expect(examples.crops.length).toBeGreaterThan(50);
    for (const { size, target, subject, crop, box, cut } of examples.crops) {
      const got = cropPlace(size, target, subject, crop ?? undefined);
      got.box.forEach((v, i) => expect(v).toBeCloseTo(box[i], 2));
      expect(got.cut).toBe(cut);
    }
  });

  it("puts the photos of a layout in the same places", () => {
    for (const { layout, size, gap, lines, frames } of examples.frames) expect(framesOf(layout, size, lines, gap, examples.space)).toEqual(frames);
  });
});

describe("moving a picture in its frame", () => {
  const size: Size = [6000, 4000];

  it("fills the frame however it's cropped", () => {
    for (const { size, target, subject, crop } of examples.crops) {
      const { left, top, width, height } = spotOf(size, target, subject, crop ?? undefined);
      expect(left).toBeLessThanOrEqual(1e-9);
      expect(top).toBeLessThanOrEqual(1e-9);
      expect(left + width).toBeGreaterThanOrEqual(1 - 1e-9);
      expect(top + height).toBeGreaterThanOrEqual(1 - 1e-9);
      // Never stretched.
      expect((width * target[0]) / (height * target[1])).toBeCloseTo(size[0] / size[1], 6);
    }
  });

  it("keeps what's under the finger there while it zooms", () => {
    const from = { x: 0.3, y: 0.6 };
    const at = { x: 0.35, y: 0.5 };
    const start = { x: 0.5, y: 0.5, z: 1.5 };
    const under = (crop: Place, p: typeof from) => {
      const s = spotOf(size, FEED, null, crop);
      return [(p.x - s.left) / s.width, (p.y - s.top) / s.height];
    };
    const next = moveCrop(size, FEED, null, start, from, at, 1.6, 5);
    expect(next.z).toBeCloseTo(2.4);
    under(next, at).forEach((v, i) => expect(v).toBeCloseTo(under(start, from)[i], 3));
  });

  it("stops at the edges and the limits, and starts from where the automatic crop is", () => {
    const far = moveCrop(size, FEED, null, undefined, { x: 0, y: 0 }, { x: 9, y: 9 }, 1, 5);
    expect(spotOf(size, FEED, null, far).left).toBeCloseTo(0, 4);
    expect(moveCrop(size, FEED, null, far, { x: 0.5, y: 0.5 }, { x: 0.5, y: 0.5 }, 100, 5).z).toBe(5);
    expect(moveCrop(size, FEED, null, far, { x: 0.5, y: 0.5 }, { x: 0.5, y: 0.5 }, 0.01, 5).z).toBe(1);
    const subject: Box = [0.7, 0.4, 0.1, 0.1];
    const still = moveCrop(size, FEED, subject, undefined, { x: 0, y: 0 }, { x: 0, y: 0 }, 1, 5);
    expect(spotOf(size, FEED, subject, still).left).toBeCloseTo(spotOf(size, FEED, subject).left, 3);
  });

  it("shows all of it in the middle", () => {
    expect(spotOf([4000, 2000], [1000, 1000], null, { whole: true })).toEqual({ left: 0, top: 0.25, width: 1, height: 0.5, cut: false });
  });
});

describe("layouts", () => {
  it("moves a line and leaves room on both sides", () => {
    const lines: Lines = { bands: [0.6, 0.4], cells: [[1], [0.5, 0.5]] };
    expect(moveLine(lines, { band: null, at: 0 }, -0.1, 0.15).bands).toEqual([0.5, 0.5]);
    expect(moveLine(lines, { band: null, at: 0 }, 9, 0.15).bands).toEqual([0.85, 0.15]);
    expect(moveLine(lines, { band: 1, at: 0 }, -9, 0.15)).toEqual({ bands: [0.6, 0.4], cells: [[1], [0.15, 0.85]] });
  });

  it("has a line to drag exactly between two photos", () => {
    const size: Size = [1000, 1000];
    for (const layout of layouts) {
      const frames = framesOf(layout.key, size, layout, false, 0);
      const lines = linesOf(layout.key, layout);
      expect(lines).toHaveLength(frames.length - 1);
      for (const { upright, x, y, length } of lines) {
        const [near, far, from, to] = upright ? [2, 0, 1, 3] : [3, 1, 0, 2];
        const [at, start] = upright ? [x, y] : [y, x];
        const touching = (edge: number) => frames.filter((f) => Math.abs(f[edge] - at * 1000) <= 1 && f[from] >= start * 1000 - 1 && f[to] <= (start + length) * 1000 + 1);
        expect([touching(near).length, touching(far).length].every(Boolean), `${layout.key} ${x} ${y}`).toBe(true);
      }
    }
  });

  it("puts wide photos on top of each other and tall ones side by side", () => {
    expect(asStories([wide(1), wide(2)], known)[0].layout).toBe("rows-1-1");
    expect(asStories([1, 2].map((id) => ({ id, size: [2000, 6000], subject: null })), known)[0].layout).toBe("columns-1-1");
  });

  it("counts a cut face as losing all of it", () => {
    expect(lost({ ...wide(1), subject: [0, 0.3, 1, 0.1] }, STORY)).toBe(1);
    expect(lost(wide(1), [6000, 4000])).toBe(0);
  });

  it("joins photos where the first one was, and gives what stays behind a layout of its own", () => {
    const before = [alone(1), ...asStories([2, 3, 4].map(wide), known), alone(5)];
    const after = joinStories(before, [5, 3], wide, known);
    expect(after.map((s) => s.photos)).toEqual([[1], [5, 3], [2, 4]]);
    for (const s of after) if (s.layout) expect(holds(s.layout)).toBe(s.photos.length);
    expect(leaveStory(after, 5, wide, known).map((s) => s.photos)).toEqual([[1], [3], [5], [2, 4]]);
  });

  it("never makes a story of five", () => {
    const six = asStories([1, 2, 3, 4, 5, 6].map(wide), known);
    expect(six.map((s) => s.photos.length)).toEqual([6]);
    expect(leaveStory(six, 2, wide, known).map((s) => s.photos)).toEqual([[1, 3, 4, 5], [6], [2]]);
  });

  it("joins, splits and moves posts", () => {
    expect(joinPosts([[1], [2, 3], [4]], [4, 2])).toEqual([[1], [4, 2], [3]]);
    expect(leavePost([[1, 2, 3], [4]], 2)).toEqual([[1, 3], [2], [4]]);
    expect(moved([1, 2, 3, 4], 0, 2)).toEqual([2, 3, 1, 4]);
    expect(swapped([1, 2, 3], 1, 3)).toEqual([3, 2, 1]);
  });
});

describe("suggestions", () => {
  const at = (time: string, changes = {}) => ({ taken: `2026-05-01T${time}:00`, w: 6000, h: 4000, ...changes });
  const suggest = (...items: ReturnType<typeof make>[]) => {
    const byId = new Map(items.map((m) => [m.id, m]));
    return suggestions(items.map((m) => alone(m.id)), (id) => byId.get(id), (id) => ({ id, size: [byId.get(id)!.w, byId.get(id)!.h], subject: null }), known).map((s) => s.ids);
  };

  it("puts wide photos of one moment together", () => {
    expect(suggest(make(1, at("10:00")), make(2, at("10:05")), make(3, at("10:09")), make(4, at("15:00")))).toEqual([[1, 2, 3]]);
    expect(suggest(make(1, at("10:00", { part: 1 })), make(2, at("14:00", { part: 1 })))).toEqual([[1, 2]]);
  });

  it("leaves alone what looks good on its own, what's from elsewhere, and videos", () => {
    const tall = { w: 3000, h: 5000 };
    expect(suggest(make(1, at("10:00", tall)), make(2, at("10:01", tall)))).toEqual([]);
    expect(suggest(make(1, at("10:00", { part: 1 })), make(2, at("10:01", { part: 2 })))).toEqual([]);
    expect(suggest(make(1, at("10:00")), make(2, at("10:01", { kind: "video" })))).toEqual([]);
  });
});
