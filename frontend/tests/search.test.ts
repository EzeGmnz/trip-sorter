import { describe, expect, it } from "vitest";
import { applyFilter, EVERYTHING, facetCounts, filterQuery, hasMore, orderOf, parseFilter, TO_SORT, type Filter, type Matches } from "@/lib/filter";
import { isNamed, suggest, tidy, understand } from "@/lib/search";
import { make } from "./make";

const names = {
  people: [{ id: 1, name: "Ana" }, { id: 2, name: "José Luis" }],
  parts: [{ id: 5, name: "Peña Palace" }, { id: 6, name: "Sintra" }],
  collections: [{ id: 9, name: "Portugal tiles" }],
  days: ["2026-05-03", "2026-05-04", "2026-05-11"],
};
const read = (text: string) => understand(text, names);

describe("what someone typed", () => {
  it("takes out names, whatever the accents and capitals, and leaves what describes the photo", () => {
    expect(read("Ana beach")).toMatchObject({ who: [1], words: "beach" });
    expect(read("jose luis con perro")).toMatchObject({ who: [2], words: "perro" });
    expect(read("tiles in pena palace")).toMatchObject({ part: [5], words: "tiles" });
    expect(read("ana en sintra")).toMatchObject({ who: [1], part: [6], words: "" });
    expect(read("portugal tiles")).toMatchObject({ set: [9], words: "" });
    // Without a name every word counts, and a name inside a word isn't one.
    expect(read("dog on the beach").words).toBe("dog on the beach");
    expect(read("banana")).toMatchObject({ who: [], words: "banana" });
  });

  it("knows the days of the trip in English and Spanish", () => {
    for (const text of ["3 May", "May 3", "3rd may", "3 de mayo", "2026-05-03"]) expect(read(text)).toMatchObject({ day: ["2026-05-03"], words: "" });
    expect(read("lunes").day).toEqual(["2026-05-04", "2026-05-11"]);
    expect(read("sunset 4 may")).toMatchObject({ day: ["2026-05-04"], words: "sunset" });
    // Not a day of the trip, so it's only words.
    expect(read("9 may")).toMatchObject({ day: [], words: "9 may" });
  });

  it("offers names for what's being typed", () => {
    expect(suggest("beach an", names)[0]).toMatchObject({ kind: "Person", name: "Ana", rest: "beach" });
    expect(suggest("pal", names)[0]).toMatchObject({ kind: "Part", value: 5 });
    expect(suggest("", names).map((s) => s.kind)).not.toContain("Day");
  });

  it("finds files by name, but not by a letter or two", () => {
    expect(isNamed(make(1, { file: "DSC_0123.NEF" }), "dsc_01")).toBe(true);
    expect(isNamed(make(1, { file: "DSC_0123.NEF" }), "ds")).toBe(false);
  });
});

describe("a search as a filter", () => {
  const items = [make(1), make(2, { who: [1] }), make(3, { who: [1], votes: { 1: "album" } }), make(4, { in: [9] }), make(5, { error: "Damaged" })];
  const found: Matches = { words: "tiles", places: new Map([[3, 0], [1, 1], [2, 2], [4, 3]]), likely: 2 };
  const viewer = { me: 1, similar: new Set<number>(), found };
  const show = (changes: Partial<Filter>, v: typeof viewer | Omit<typeof viewer, "found"> = viewer) => applyFilter(items, { ...EVERYTHING, find: "tiles", order: "best", ...changes }, v).map((m) => m.id);

  it("shows what probably matches, best first, and more when asked", () => {
    expect(show({})).toEqual([3, 1]);
    expect(show({ more: 1 })).toEqual([3, 1, 2, 4]);
    expect(show({ order: "oldest" })).toEqual([1, 3]);
    expect(show({ who: [1] })).toEqual([3]);
    expect(show({ find: "p4", more: 0 })).toEqual([]);
    expect(show({ find: "p4." })).toEqual([4]);
    expect([hasMore({ ...EVERYTHING, find: "tiles" }, found), hasMore({ ...EVERYTHING, find: "tiles", more: 1 }, found), hasMore(EVERYTHING, found)]).toEqual([true, false, false]);
  });

  it("shows nothing yet while it looks, or when the answer is for other words", () => {
    expect(show({}, { me: 1, similar: new Set() })).toEqual([]);
    expect(show({ find: "doors" })).toEqual([]);
    expect(items.toSorted(orderOf({ ...EVERYTHING, find: "doors", order: "best" }, found)).map((m) => m.id)).toHaveLength(5);
  });

  it("counts by it and filters by collection", () => {
    expect(facetCounts(items, { ...EVERYTHING, find: "tiles" }, viewer).choice).toEqual(new Map([["todo", 1], ["album", 1]]));
    expect(show({ find: "", set: [9], order: "oldest" })).toEqual([4]);
  });

  it("lives in the address, best first unless told otherwise", () => {
    const filter = { ...EVERYTHING, who: [1], find: "puerta azul", order: "best" as const };
    expect(filterQuery(filter, EVERYTHING)).toBe("who=1&find=puerta+azul");
    expect(parseFilter("who=1&find=puerta+azul", EVERYTHING)).toEqual(filter);
    expect(filterQuery({ ...filter, order: "oldest", more: 2, choice: ["todo"] }, TO_SORT)).toBe("who=1&find=puerta+azul&more=2&order=oldest");
    expect(parseFilter("order=best&more=3", EVERYTHING)).toEqual(EVERYTHING);
    expect(filterQuery({ ...EVERYTHING, order: "best" }, EVERYTHING)).toBe("");
    expect(tidy(" 100% a&b=c ")).toBe("100 a b c");
  });
});
