import { describe, expect, it } from "vitest";
import { applyFilter, describeFilter, EVERYTHING, facetCounts, filterParts, filterQuery, FLAGS, isNarrowed, parseFilter, similarGroups, TO_SORT, type Filter, inReview, type ReviewFlag } from "@/lib/filter";
import type { Item } from "@/lib/api";
import { differs, withChange } from "@/lib/media";
import { make } from "./make";

const items = [
  make(1, { source: 1 }),
  make(2, { source: 1, votes: { 1: "maybe", 2: "album" }, group: 4 }),
  make(3, { source: 2, votes: { 1: "album", 2: "album" }, group: 4, soft: true, faces: 2 }),
  make(12, { source: 2, kind: "video", votes: { 1: "maybe" } }),
  make(13, { source: 1, kind: "video" }),
  make(14, { source: 1, faces: 1, group: 9 }),
  make(15, { error: "Damaged" }),
];
const viewer = { me: 1, similar: similarGroups(items) };
const find = (changes: Partial<Filter>) => applyFilter(items, { ...EVERYTHING, ...changes }, viewer).map((m) => m.id);

describe("filter", () => {
  it("lets everything through when nothing is chosen, unreadable files too", () => {
    expect(find({})).toEqual([1, 2, 3, 12, 13, 14, 15]);
    expect(find({ type: ["photo"] })).not.toContain(15);
  });

  it("widens within a facet and narrows between them", () => {
    expect(find({ choice: ["todo"] })).toEqual([1, 13, 14]);
    expect(find({ choice: ["todo", "maybe"] })).toEqual([1, 2, 12, 13, 14]);
    expect(find({ choice: ["todo", "maybe"], type: ["video"] })).toEqual([12, 13]);
    expect(find({ choice: ["todo", "maybe"], type: ["video"], source: [2] })).toEqual([12]);
    expect(find({ day: ["2026-05-01"], choice: ["album"] })).toEqual([3]);
    expect(find({ day: ["2026-05-01", "2026-05-02"], choice: ["todo"] })).toEqual([1, 13, 14]);
  });

  it("knows blurry, similar, people and disagreement", () => {
    expect(find({ blurry: true })).toEqual([3]);
    expect(find({ people: true })).toEqual([3, 14]);
    expect(find({ disagree: true })).toEqual([2]);
    // Photo 14 is alone in its group, so there's nothing to compare it with.
    expect(find({ similar: true })).toEqual([2, 3]);
  });

  it("can put the newest first", () => {
    expect(find({ choice: ["todo"], order: "newest" })).toEqual([14, 13, 1]);
  });
});

describe("rotation, shape and sharpness", () => {
  const shots = [make(1, { sharp: 0.2, unsure: true }), make(2, { w: 3000, h: 4000, sharp: 0.01 }), make(3, { kind: "video" }), make(4, { sharp: 0.1 })];
  const shown = (changes: Partial<Filter>, held?: Set<number>) => applyFilter(shots, { ...EVERYTHING, ...changes }, { me: 1, similar: new Set(), held }).map((m) => m.id);

  it("finds photos by shape and by rotation to check", () => {
    expect(shown({ shape: ["vertical"] })).toEqual([2]);
    expect(shown({ shape: ["horizontal"], type: ["photo"] })).toEqual([1, 4]);
    expect(shown({ unsure: true })).toEqual([1]);
  });

  it("keeps a photo that was just turned among the ones to check", () => {
    expect(shown({ unsure: true }, new Set([4]))).toEqual([1, 4]);
  });

  it("puts the least sharp first, and videos last", () => {
    expect(shown({ order: "soft" })).toEqual([2, 4, 1, 3]);
  });
});

describe("counts beside the options", () => {
  it("go by the other facets, not their own", () => {
    const counts = facetCounts(items, { ...EVERYTHING, choice: ["todo"], type: ["video"] }, viewer);
    expect(counts.total).toBe(1);
    expect(Object.fromEntries(counts.choice)).toEqual({ todo: 1, maybe: 1, album: 0 });
    expect(Object.fromEntries(counts.type)).toEqual({ photo: 2, video: 1 });
    expect(Object.fromEntries(counts.day)).toEqual({ "2026-05-01": 0, "2026-05-02": 1 });
    expect(Object.fromEntries(counts.source)).toEqual({ 1: 1, 2: 0 });
    expect(counts.flags).toEqual({ ...Object.fromEntries(Object.keys(FLAGS).map((f) => [f, 0])), blurry: 0, unsure: 0, similar: 0, people: 0, disagree: 0, broken: 0 });
  });

  it("match what choosing the option gives", () => {
    const all = [...items, make(16, { h: 9000, votes: { 1: "maybe" }, who: [1], in: [5], part: 3 }), make(17, { who: [1, 2], in: [5, 6], part: 4, soft: true })];
    for (const filter of [EVERYTHING, { ...EVERYTHING, choice: ["maybe" as const], day: ["2026-05-01"] }, { ...EVERYTHING, who: [1], people: true }, { ...EVERYTHING, set: [5], shape: ["horizontal" as const], part: [3, 4] }]) {
      const { total, flags, ...facets } = facetCounts(all, filter, viewer);
      const shown = (changes: Partial<Filter>) => applyFilter(all, { ...filter, ...changes }, viewer).filter((m) => !m.error).length;
      expect(total).toBe(shown({}));
      for (const [facet, options] of Object.entries(facets)) {
        expect(options.size, facet).toBeGreaterThan(0);
        for (const [option, n] of options) expect(n, `${facet} ${option}`).toBe(shown({ [facet]: [option] }));
      }
      for (const [flag, n] of Object.entries(flags)) if (flag !== "broken") expect(n, flag).toBe(shown({ [flag]: true }));
    }
  });
});

describe("address", () => {
  it("is readable and comes back the same", () => {
    const filter: Filter = { ...EVERYTHING, choice: ["todo", "maybe"], type: ["video"], day: ["2026-05-05"], source: [2], shape: ["vertical"], people: true, who: [1, 7], part: [0, 3], set: [4], find: "red boat", more: 2, order: "newest" };
    const query = filterQuery(filter, EVERYTHING);
    expect(query).toBe("choice=todo,maybe&type=video&shape=vertical&people=1&day=2026-05-05&source=2&who=1,7&part=0,3&set=4&find=red+boat&more=2&order=newest");
    expect(parseFilter(query, EVERYTHING)).toEqual(filter);
  });

  it("ignores what it doesn't know", () => {
    expect(parseFilter("choice=maybe,loved&type=gif&day=yesterday,2026-05-05&source=x&order=random&blurry=yes&foo=1", EVERYTHING)).toEqual({ ...EVERYTHING, choice: ["maybe"], day: ["2026-05-05"] });
    expect(parseFilter("choice=loved", TO_SORT)).toEqual(TO_SORT);
  });

  it("is empty for the usual filter and says so when sorting shows everything", () => {
    expect(filterQuery(TO_SORT, TO_SORT)).toBe("");
    expect(parseFilter("", TO_SORT)).toEqual(TO_SORT);
    expect(filterQuery(EVERYTHING, TO_SORT)).toBe("choice=all");
    expect(parseFilter("choice=all", TO_SORT)).toEqual(EVERYTHING);
  });

  it("treats every option of a facet as none", () => {
    expect(parseFilter("choice=todo,album,share,maybe,reject&type=photo,video", TO_SORT)).toEqual(EVERYTHING);
  });
});

it("drops one part and keeps the rest", () => {
  const filter: Filter = { ...EVERYTHING, type: ["video"], choice: ["maybe", "album"], day: ["2026-05-05", "2026-05-06", "2026-05-07"], blurry: true };
  const without = (label: string) => ({
    ...filter,
    ...filterParts(filter)
      .find((p) => p.label === label)!
      .without(filter),
  });
  expect(filterParts(filter).map((p) => p.label)).toEqual(["Videos", "Not sure", "Album", "May be blurry", "3 days"]);
  expect(without("Album")).toEqual({ ...filter, choice: ["maybe"] });
  expect(without("3 days")).toEqual({ ...filter, day: [] });
  expect(without("May be blurry")).toEqual({ ...filter, blurry: false });
});

it("reads as plain words", () => {
  const sources = [{ id: 2, kind: "folder" as const, label: "iPhone", managed: false, count: 1, problems: [] }];
  expect(describeFilter({ ...EVERYTHING, type: ["video"], choice: ["maybe"], day: ["2026-05-05"] })).toBe("Videos, not sure, 5 May");
  expect(describeFilter({ ...EVERYTHING, blurry: true, day: ["2026-05-05", "2026-05-06", "2026-05-07"], source: [2] }, sources)).toBe("May be blurry, 3 days, iPhone");
  expect(describeFilter(EVERYTHING)).toBe("");
  expect(isNarrowed({ ...EVERYTHING, order: "newest" })).toBe(false);
});

describe("files that couldn't be opened", () => {
  it("can be listed on their own", () => {
    expect(find({ broken: true })).toEqual([15]);
    expect(find({ broken: true, type: ["video"] })).toEqual([]);
    expect(parseFilter("broken=1", EVERYTHING).broken).toBe(true);
    expect(facetCounts(items, EVERYTHING, viewer).flags.broken).toBe(1);
  });
});

describe("looking at each other's choices", () => {
  const listed = (items: Item[], flag: ReviewFlag, me = 1) => items.filter((m) => inReview(flag, m, me)).map((m) => m.id);

  it("compares votes when everyone reviews everything", () => {
    const items = [
      make(1, { votes: { 1: "reject", 2: "album" } }),
      make(2, { votes: { 1: "share", 2: "maybe" } }),
      make(3, { votes: { 1: "album", 2: "share" } }),
      make(4, { votes: { 1: "album", 2: "album" } }),
      make(5, { votes: { 2: "share" } }),
      make(6, { votes: { 1: "maybe" } }),
      make(7, { votes: { 1: "reject", 2: "reject" } }),
    ];
    expect(listed(items, "theypicked")).toEqual([1]);
    expect(listed(items, "ipicked")).toEqual([2]);
    expect(listed(items, "theypicked", 2)).toEqual([2]);
    expect(listed(items, "notsure")).toEqual([2, 6]);
    expect(listed(items, "disagree")).toEqual([1, 2, 3]);
    expect(listed(items, "picks")).toEqual([1, 2, 3, 4, 5]);
  });

  it("lists what a split deck leaves to look at", () => {
    const by = (person: number, choice: "album" | "reject") => ({ choice, by: person, tag: "t" });
    const items = [
      make(1, { decided: by(2, "reject"), stuck: false }),
      make(2, { decided: by(2, "reject"), stuck: false, votes: { 1: "reject", 2: "reject" } }),
      make(3, { decided: by(1, "reject"), stuck: false }),
      make(4, { decided: null, stuck: true }),
      make(5, { decided: by(2, "album"), stuck: false, votes: { 1: "maybe" } }),
    ];
    expect([listed(items, "theirno"), listed(items, "theirno", 2)]).toEqual([[1], [3]]);
    expect(listed(items, "notsure")).toEqual([4]);
    expect(listed(items, "picks")).toEqual([5]);
  });

  it("opens in Sort with every choice, and stays in the address", () => {
    const query = filterQuery({ ...EVERYTHING, theypicked: true }, TO_SORT);
    expect(query).toBe("choice=all&theypicked=1");
    expect(parseFilter(query, TO_SORT)).toEqual({ ...EVERYTHING, theypicked: true });
  });
});

it("narrows by who is in the photos, next to every other filter", () => {
  const items = [make(1, { who: [7], soft: true }), make(2, { who: [7, 8] }), make(3, { who: [8] }), make(4)];
  const viewer = { me: 1, similar: new Set<number>() };
  const ids = (filter: Partial<Filter>) => applyFilter(items, { ...EVERYTHING, ...filter }, viewer).map((m) => m.id);
  expect(ids({ who: [7] })).toEqual([1, 2]);
  expect(ids({ who: [7, 8] })).toEqual([1, 2, 3]);
  expect(ids({ who: [7], blurry: true })).toEqual([1]);
  expect(Object.fromEntries(facetCounts(items, { ...EVERYTHING, who: [7] }, viewer).who)).toEqual({ 7: 2, 8: 2 });
  const query = filterQuery({ ...EVERYTHING, who: [7, 8] }, EVERYTHING);
  expect(query).toBe("who=7,8");
  expect(parseFilter(query, EVERYTHING).who).toEqual([7, 8]);
  expect(describeFilter({ ...EVERYTHING, blurry: true, who: [7] }, [], [{ id: 7, name: "Ana" }])).toBe("May be blurry, Ana");
});

it("filters by part, or by being in none", () => {
  const items = [make(1, { part: 3 }), make(2, { part: 4 }), make(3)];
  const viewer = { me: 1, similar: new Set<number>() };
  const shown = (part: number[]) => applyFilter(items, { ...EVERYTHING, part }, viewer).map((m) => m.id);
  expect([shown([3]), shown([3, 0]), shown([])]).toEqual([[1], [1, 3], [1, 2, 3]]);
  expect(facetCounts(items, { ...EVERYTHING, part: [3] }, viewer).part).toEqual(new Map([[3, 1], [4, 1], [0, 1]]));
  expect(filterQuery({ ...EVERYTHING, part: [3, 0] }, EVERYTHING)).toBe("part=3,0");
  expect(parseFilter("part=0,3,x", EVERYTHING).part).toEqual([0, 3]);
  expect(describeFilter({ ...EVERYTHING, blurry: true, part: [3, 0] }, [], [], [{ id: 3, name: "Sintra" }])).toBe("May be blurry, Sintra, Not in a part");
});

it("lists what someone kept before, until the owner says no again", () => {
  const viewer = { me: 1, similar: new Set<number>() };
  const [unsure, split] = [make(1, { votes: { 1: "reject", 2: "maybe" }, rescued: true }), make(2, { votes: { 1: "reject" }, rescued: true, decided: { choice: "reject", by: 1, tag: "t" } })];
  const shown = (item: Item, flag: ReviewFlag) => applyFilter([item], { ...EVERYTHING, [flag]: true }, viewer).length;
  expect([shown(unsure, "theypicked"), shown(split, "theirno")]).toEqual([1, 1]);
  const again = [unsure, split].map((item) => withChange(item, 1, { choice: "reject", seen: ["t"] }, true));
  expect([shown(again[0], "theypicked"), shown(again[1], "theirno"), differs(unsure, 1, "reject"), differs(again[0], 1, "reject")]).toEqual([0, 0, true, false]);
  expect(withChange(unsure, 1, { choice: "reject", undo: true }, true).rescued).toBe(true);
});
