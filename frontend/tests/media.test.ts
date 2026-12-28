import { describe, expect, it } from "vitest";
import { byDay, byTime, countChoices, finishPlan, groupsOf, matches, sharpest, withVote, type Filter } from "@/lib/media";
import { make } from "./make";

const ME = 1;

describe("filters", () => {
  const items = [
    make(1),
    make(2, { votes: { 1: "maybe", 2: "album" } }),
    make(3, { soft: true, votes: { 1: "album", 2: "album" } }),
    make(4, { kind: "video", votes: { 2: "share" } }),
    make(5, { error: "Damaged" }),
  ];
  const ids = (filter: Filter) => items.filter((m) => matches(m, filter, ME)).map((m) => m.id);

  it("picks the right items and never the unreadable ones", () => {
    expect(ids("todo")).toEqual([1, 4]);
    expect(ids("all")).toEqual([1, 2, 3, 4]);
    expect(ids("soft")).toEqual([3]);
    expect(ids("video")).toEqual([4]);
    expect(ids("maybe")).toEqual([2]);
    expect(ids("disagree")).toEqual([2]);
  });

  it("counts each choice", () => {
    expect(countChoices(items, ME)).toEqual({ todo: 2, share: 0, album: 1, maybe: 1, reject: 0, unreadable: 1, total: 4 });
  });
});

it("hides others' votes again when someone other than the owner takes theirs back", () => {
  const item = make(1, { votes: { 1: "album", 2: "reject" } });
  expect(withVote(item, 2, null, false).votes).toEqual({});
  expect(withVote(item, 1, null, true).votes).toEqual({ 2: "reject" });
  expect(withVote(item, 2, "share", false).votes).toEqual({ 1: "album", 2: "share" });
});

it("sorts by capture time, then name", () => {
  const items = [make(3, { taken: null }), make(2, { taken: "2026-05-02T09:00:00" }), make(1, { taken: "2026-05-02T09:00:00" })];
  expect(items.sort(byTime).map((m) => m.id)).toEqual([3, 1, 2]);
});

describe("similar shots", () => {
  const items = [make(1, { group: 9, sharp: 0.2 }), make(2, { group: 9, sharp: 0.5 }), make(3, { group: 8 }), make(4)];

  it("groups them and leaves out groups of one", () => {
    expect(groupsOf(items, { 9: false, 8: false }, ME, true).map((g) => [g.id, g.items.length, g.resolved])).toEqual([[9, 2, false]]);
  });

  it("follows the Mac for the owner and own votes for anyone else", () => {
    const voted = items.map((m) => withVote(m, 2, "album", false));
    expect(groupsOf(voted, { 9: false }, 2, false)[0].resolved).toBe(true);
    expect(groupsOf(items.map((m) => withVote(m, 2, "maybe", false)), { 9: true }, 2, false)[0].resolved).toBe(false);
    expect(groupsOf(items, { 9: true }, ME, true)[0].resolved).toBe(true);
  });

  it("marks the sharpest only when one clearly leads", () => {
    expect(sharpest(items)).toBe(2);
    expect(sharpest([make(1, { sharp: 0.3 }), make(2, { sharp: 0.3 })])).toBeNull();
    expect(sharpest([make(1), make(2)])).toBeNull();
  });
});

it("splits the grid by day", () => {
  const items = [make(1, { error: "Damaged", taken: "1970-01-01T00:00:00" }), make(2), make(3), make(12)];
  expect(byDay(items).map((d) => [d.day, d.items.length])).toEqual([["", 1], ["2026-05-01", 2], ["2026-05-02", 1]]);
});

it("plans the finish: linked files stay, Takeout photos aren't copied twice", () => {
  const sources = [
    { id: 1, kind: "card" as const, label: "", managed: true, count: 0, problems: [] },
    { id: 2, kind: "folder" as const, label: "", managed: false, count: 0, problems: [] },
    { id: 3, kind: "takeout" as const, label: "", managed: true, count: 0, problems: [] },
  ];
  const items = [
    make(1, { votes: { 1: "share" } }),
    make(2, { votes: { 1: "album" } }),
    make(3, { source: 3, votes: { 1: "album" } }),
    make(4, { source: 3, votes: { 1: "share" }, kind: "video" }),
    make(5, { votes: { 1: "reject" } }),
    make(6, { source: 2, votes: { 1: "reject" } }),
    make(7, { votes: { 2: "share" } }),
    make(8, { votes: { 1: "maybe" } }),
  ];
  expect(finishPlan(items, sources, ME)).toEqual({ album: 3, feedAndStories: 1, shareVideos: 1, inGoogle: 1, rejectsMoved: 1, rejectsLeft: 1 });
});
