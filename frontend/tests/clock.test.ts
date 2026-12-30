import { describe, expect, it } from "vitest";
import { apart, between, cameraName, correctedAt, daysOf, nearest, preview, saidAt } from "@/lib/clock";
import { changedSince } from "@/lib/media";
import { make } from "./make";

const at = (id: number, taken: string, shift = 0) => make(id, { taken, shift });
const by = (seconds: number, since: string | null = null, until: string | null = null) => ({ seconds, since, until });

describe("a camera's clock", () => {
  // Over midnight and a month's end, the hour that summer time skips, a leap day and a year's end. The backend tests the same ones.
  it.each([
    ["2026-04-30T23:30:00.250000", 3600, "2026-05-01T00:30:00.250"],
    ["2026-03-29T01:30:00", 7200, "2026-03-29T03:30:00.000"],
    ["2028-02-28T23:59:59", 1, "2028-02-29T00:00:00.000"],
    ["2028-03-01T05:00:00", -86400, "2028-02-29T05:00:00.000"],
    ["2027-01-01T02:00:00", -10800, "2026-12-31T23:00:00.000"],
  ])("%s and %i seconds", (said, seconds, right) => {
    expect(correctedAt(at(1, said), by(seconds))).toBe(right);
    // What was put right already starts from the camera's time again, so it never adds up.
    expect(correctedAt(at(1, right, seconds), by(seconds))).toBe(right);
    expect(saidAt(at(1, right, seconds)).slice(0, 19)).toBe(said.slice(0, 19));
  });

  it("only changes the days it's for, by what the camera said", () => {
    const m = at(1, "2026-05-03T01:00:00", 7200);
    expect(correctedAt(m, by(3600, "2026-05-02"))).toBe("2026-05-03T00:00:00.000");
    expect(correctedAt(m, by(3600, "2026-05-03"))).toBe("2026-05-02T23:00:00.000");
    expect(correctedAt(m, by(3600, null, "2026-05-01"))).toBe("2026-05-02T23:00:00.000");
  });

  it("works out how far off it was from two photos", () => {
    expect(between(at(1, "2026-04-30T23:59:50.400"), at(2, "2026-05-01T02:00:00"))).toBe(7210);
    // One that's put right already counts by what its camera said.
    expect(between(at(1, "2026-05-01T02:00:00", 7200), at(2, "2026-05-01T01:00:00", 60))).toBe(3600);
  });

  it("says it in words", () => {
    expect([90061, -5400, 3605, 0, 172800].map(apart)).toEqual(["1 day 1 h 1 min 1 s later", "1 h 30 min earlier", "1 h 5 s later", "", "2 days later"]);
    expect(cameraName({ name: "CAM", number: "4321", source: "" })).toBe("CAM ending in 4321");
    expect(cameraName({ name: "", number: "", source: "Card" })).toBe("Files without a camera's name, Card");
  });

  it("shows what would change", () => {
    const own = [1, 2, 3].map((n) => at(n, `2026-04-30T2${n}:10:00`));
    const others = [4, 5, 6].map((n) => at(n, `2026-05-01T0${n - 4}:00:00`));
    const plan = preview(own, others, by(3 * 3600), undefined, 4)!;
    expect(plan.near.map((p) => p.item.id)).toEqual([4, 1, 5, 2]);
    expect([plan.moved, plan.first.was, plan.first.now, plan.last.now]).toEqual([3, "2026-04-30T21:10:00.000", "2026-05-01T00:10:00.000", "2026-05-01T02:10:00.000"]);
    expect(plan.shared).toEqual([0, 3]);
    expect(preview(own, others, by(3 * 3600), 3, 3)!.near.map((p) => p.item.id)).toEqual([2, 6, 3]);
    // Nothing to compare with, nothing to change, or no photos at all.
    expect(preview(own, [], by(0))).toMatchObject({ moved: 0, shared: [0, 0], near: [{ at: "2026-04-30T21:10:00.000" }, {}, {}] });
    expect(preview([], others, by(60))).toBeUndefined();
  });

  it("finds the nearest and splits by day", () => {
    const items = [at(1, "2026-05-01T10:00:00"), at(2, "2026-05-01T12:00:00"), at(3, "2026-05-02T10:00:00")];
    expect(nearest(items, "2026-05-01T11:10:00")?.id).toBe(2);
    expect(daysOf(items, saidAt).map(([d, all]) => [d, all.length])).toEqual([["2026-05-01", 2], ["2026-05-02", 1]]);
  });

  it("is quick with a large trip", () => {
    const many = Array.from({ length: 10000 }, (_, n) => at(n, new Date(Date.UTC(2026, 4, 1) + n * 60000).toISOString().slice(0, -1)));
    const before = performance.now();
    preview(many.slice(0, 6000), many.slice(6000), by(7200));
    expect(performance.now() - before).toBeLessThan(500);
  });

  it("means that the folders aren't up to date, for what's in them", () => {
    const items = [at(1, "2026-05-01T10:00:00", 60), at(2, "2026-05-01T10:00:00", 60), at(3, "2026-05-01T10:00:00", 60), at(4, "2026-05-01T10:00:00")];
    items[0].made = ["album", 1, null, "", 0];
    items[1].made = ["album", 1, null, "", 60];
    items[2].made = ["", 1, null, "", 0];
    items[3].made = ["album", 1, null, ""];
    for (const m of [items[0], items[1], items[3]]) m.votes = { 1: "album" };
    expect(changedSince(items, [], 1).map((m) => m.id)).toEqual([1]);
  });
});
