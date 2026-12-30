import { describe, expect, it } from "vitest";
import { byDay, byTime, changedCopies, changedSince, countChoices, coverOf, finishPlan, groupsOf, highlights, photoName, reuseItems, sharpest, spread, swipesSaved, withChange } from "@/lib/media";
import type { Choice, Item, Source } from "@/lib/api";
import { keepInView } from "@/lib/picture";
import { make } from "./make";

const ME = 1;

it("counts each choice, and unreadable files apart", () => {
  const items = [make(1), make(2, { votes: { 1: "maybe" } }), make(3, { votes: { 1: "album" } }), make(4, { votes: { 2: "share" } }), make(5, { error: "Damaged" })];
  expect(countChoices(items, ME)).toEqual({ todo: 2, share: 0, album: 1, maybe: 1, reject: 0, unreadable: 1, total: 4 });
});

describe("a refreshed list", () => {
  const before = [make(1, { face: [0, 0, 1, 1] }), make(2)];

  it("is the same list when nothing changed", () => {
    expect(reuseItems(before, [make(1, { face: [0, 0, 1, 1] }), make(2)])).toBe(before);
  });

  it("keeps every item that didn't change", () => {
    const after = reuseItems(before, [make(1, { face: [0, 0, 1, 1] }), make(2, { votes: { 1: "album" } }), make(3)]);
    expect(after[0]).toBe(before[0]);
    expect(after[1]).not.toBe(before[1]);
    expect(after.map((m) => m.id)).toEqual([1, 2, 3]);
  });
});

it("picks photos that stand for the trip", () => {
  const items = [
    make(1, { votes: { 1: "reject" } }),
    make(2, { group: 5, votes: { 1: "album" } }),
    make(3, { group: 5, votes: { 1: "share" } }),
    make(4, { votes: { 1: "share" } }),
    make(5, { kind: "video", votes: { 1: "share" } }),
    make(6),
    make(7, { error: "Damaged" }),
  ];
  expect(highlights(items, ME, 6).map((m) => m.id)).toEqual([2, 4, 6]);
  expect(highlights(items, ME, 1).map((m) => m.id)).toEqual([4]);
});

it("hides others' votes again when someone other than the owner takes theirs back", () => {
  const item = make(1, { votes: { 1: "album", 2: "reject" } });
  expect(withChange(item, 2, { choice: null }, false).votes).toEqual({});
  expect(withChange(item, 1, { choice: null }, true).votes).toEqual({ 2: "reject" });
  expect(withChange(item, 2, { choice: "share" }, false).votes).toEqual({ 1: "album", 2: "share" });
});

it("sorts by capture time, then name", () => {
  // A burst: the camera numbers them, and they have the same second.
  const at = "2026-05-02T09:00:00";
  const items = [make(4, { taken: at, file: "B.jpg" }), make(3, { taken: null }), make(2, { taken: at, file: "C.jpg" }), make(1, { taken: at, file: "B.jpg" }), make(5, { taken: at, file: "A.jpg" })];
  expect(items.sort(byTime).map((m) => m.id)).toEqual([3, 5, 1, 4, 2]);
});

describe("similar shots", () => {
  const items = [make(1, { group: 9, sharp: 0.2 }), make(2, { group: 9, sharp: 0.5 }), make(3, { group: 8 }), make(4)];

  it("groups them and leaves out groups of one", () => {
    expect(groupsOf(items, { 9: false, 8: false }, ME, true).map((g) => [g.id, g.items.length, g.resolved])).toEqual([[9, 2, false]]);
  });

  it("follows the Mac for the owner and own votes for anyone else", () => {
    const voted = items.map((m) => withChange(m, 2, { choice: "album" }, false));
    expect(groupsOf(voted, { 9: false }, 2, false)[0].resolved).toBe(true);
    expect(
      groupsOf(
        items.map((m) => withChange(m, 2, { choice: "maybe" }, false)),
        { 9: true },
        2,
        false,
      )[0].resolved,
    ).toBe(false);
    expect(groupsOf(items, { 9: true }, ME, true)[0].resolved).toBe(true);
  });

  it("are settled once each has a choice, unless the owner kept two of the same", () => {
    const chosen = (...choices: ("album" | "share" | "reject" | "maybe" | null)[]) =>
      groupsOf(
        choices.map((c, i) => make(i + 1, { group: 9, votes: c ? { [ME]: c } : {} })),
        { 9: false },
        ME,
        true,
      )[0].resolved;
    expect(chosen("share", "reject", "reject")).toBe(true);
    expect(chosen("reject", "reject")).toBe(true);
    expect(chosen("album", "share", "reject")).toBe(false);
    expect(chosen("album", "maybe")).toBe(false);
    expect(chosen("album", null)).toBe(false);
  });

  it("knows how many swipes settling them saves", () => {
    expect(swipesSaved(groupsOf(items, {}, ME, true), ME)).toBe(1);
    expect(swipesSaved(groupsOf(items, { 9: true }, ME, true), ME)).toBe(0);
  });

  it("marks the sharpest only when one clearly leads", () => {
    expect(sharpest(items)).toBe(2);
    expect(sharpest([make(1, { sharp: 0.3 }), make(2, { sharp: 0.3 })])).toBeNull();
    expect(sharpest([make(1), make(2)])).toBeNull();
  });
});

it("doesn't turn a photo back when an older list arrives late", () => {
  const turned = [make(1, { v: 2, w: 3000, h: 4000 })];
  const late = [make(1, { v: 1, guessed: true, unsure: true, votes: { 1: "album" } })];
  expect(reuseItems(turned, late)).toEqual([make(1, { v: 2, w: 3000, h: 4000, votes: { 1: "album" } })]);
  expect(reuseItems(turned, [make(1, { v: 3 })])[0].w).toBe(4000);
});

it("splits the grid by day", () => {
  const items = [make(1, { error: "Damaged", taken: "1970-01-01T00:00:00" }), make(2), make(3), make(12)];
  expect(byDay(items).map((d) => [d.day, d.items.length])).toEqual([
    ["", 1],
    ["2026-05-01", 2],
    ["2026-05-02", 1],
  ]);
});

it("plans the finish: linked files stay, and what Google has isn't copied unless its copy differs", () => {
  const source = (id: number, kind: Source["kind"], managed = true): Source => ({ id, kind, label: "", managed, count: 0, problems: [] });
  const sources = [source(1, "card"), source(2, "folder", false), source(3, "takeout"), source(4, "google")];
  // Each on its own, so one that's counted wrong can't make up for another.
  const plan = (...item: Parameters<typeof make>) => Object.entries(finishPlan([make(...item)], sources, ME)).flatMap(([k, n]) => Array<string>(n).fill(k));
  const look = { id: 1, strength: 70, own: true, key: "a:rec709:70", tone: null, trim: null };
  expect(plan(1, { votes: { 1: "share" } })).toEqual(["album", "feedAndStories"]);
  expect(plan(1, { votes: { 1: "share" }, kind: "video" })).toEqual(["album", "shareVideos"]);
  expect(plan(1, { votes: { 1: "album" } })).toEqual(["album"]);
  expect(plan(1, { votes: { 1: "album" }, look })).toEqual(["album", "looks"]);
  expect(plan(1, { votes: { 1: "reject" } })).toEqual(["rejectsMoved"]);
  expect(plan(1, { source: 2, votes: { 1: "reject" } })).toEqual(["rejectsLeft"]);
  for (const from of [3, 4]) {
    expect(plan(1, { source: from, votes: { 1: "album" } })).toEqual(["inGoogle"]);
    expect(plan(1, { source: from, votes: { 1: "share" } })).toEqual(["album", "feedAndStories"]);
    expect(plan(1, { source: from, votes: { 1: "album" }, look })).toEqual(["album", "looks"]);
    expect(plan(1, { source: from, votes: { 1: "album" }, live: true, frame: 1.2 })).toEqual(["album"]);
  }
  for (const nothing of [{ votes: { 2: "share" } }, { votes: { 1: "maybe" } }, { votes: { 1: "album" }, error: "Damaged" }] as Partial<Item>[]) expect(plan(1, nothing)).toEqual([]);
});

it("counts the copies that a look changed, because freeing the camera would leave only those in Google Photos", () => {
  const made = (choice: Choice | "", key: string) => make(1, { made: [choice, 1, null, key] });
  expect(changedCopies([made("album", "k"), made("share", "k"), made("album", ""), made("reject", "k"), made("", "k"), make(1)])).toBe(2);
});

describe("folders that are out of date", () => {
  const sources: Source[] = [
    { id: 1, kind: "card", label: "Card", managed: true, count: 1, problems: [] },
    { id: 2, kind: "folder", label: "Linked", managed: false, count: 1, problems: [] },
  ];
  const changed = (...items: Parameters<typeof changedSince>[0]) => changedSince(items, sources, ME).map((m) => m.id);

  const look = (key: string) => ({ id: 1, strength: 70, own: false, key, tone: null, trim: null });

  it("counts choices, rotations and looks that differ from what the folders were made from", () => {
    expect(
      changed(
        make(1, { votes: { 1: "album" }, made: ["album", 1, null, ""] }),
        make(2, { votes: { 1: "reject" }, made: ["album", 1, null, ""] }),
        make(3, { votes: { 1: "album" }, made: ["", 1, null, ""] }),
        make(4, { votes: { 1: "share" }, made: ["share", 1, null, ""], o: 6 }),
        make(5, { made: ["reject", 1, null, ""] }),
        make(6, { votes: { 1: "album" }, made: ["album", 1, null, ""], live: true, frame: 1.2 }),
        make(7, { votes: { 1: "album" }, made: ["album", 1, null, ""], look: look("a:rec709:70") }),
        make(8, { votes: { 1: "album" }, made: ["album", 1, null, "a:rec709:70"], look: look("") }),
      ),
    ).toEqual([2, 3, 4, 5, 6, 7, 8]);
  });

  it("leaves out changes that make no difference to them", () => {
    expect(
      changed(
        make(1, { votes: { 1: "maybe" }, made: ["", 1, null, ""] }),
        make(2, { votes: { 1: "reject" }, made: ["reject", 1, null, ""], o: 6 }),
        make(3, { votes: { 1: "reject" }, made: ["", 1, null, ""], source: 2 }),
        make(4, { votes: { 1: "album" }, made: null }),
        make(5, { made: ["", 1, null, ""], o: 8 }),
        make(6, { made: ["", 1, null, ""], error: "Damaged" }),
        make(7, { made: ["", 1, null, ""], look: look("a:rec709:70") }),
        make(8, { votes: { 1: "album" }, made: ["album", 1, null, "a:rec709:70"], look: look("a:rec709:70") }),
      ),
    ).toEqual([]);
  });
});

describe("the photo that stands for a trip or a place", () => {
  const tall = { w: 3000, h: 4000 };

  it("is one of the shape it's shown in, among those liked the most", () => {
    const items = [make(1, { ...tall, votes: { 1: "share" } }), make(2, { votes: { 1: "share" } }), make(3, { votes: { 1: "album" } }), make(4, tall)];
    expect(coverOf(items, ME)?.id).toBe(2);
    expect(coverOf(items, ME, true)?.id).toBe(1);
    // Being liked matters more than its shape.
    expect(coverOf([items[0], items[2]], ME)?.id).toBe(1);
  });

  it("is never one that was rejected while there's another, and there's always one", () => {
    expect(coverOf([make(1, { votes: { 1: "reject" } }), make(2, tall)], ME)?.id).toBe(2);
    expect(coverOf([make(1, { votes: { 1: "reject" } })], ME)?.id).toBe(1);
    expect(coverOf([], ME)).toBeUndefined();
  });

  it("is cut around the face or the subject", () => {
    expect(keepInView(make(1, { face: [0.6, 0.1, 0.2, 0.2] }))).toBe("80% 5%");
    expect(keepInView(make(1, { face: [0.9, 0.4, 0.1, 0.2] }))).toBe("100% 50%");
    expect(keepInView(make(1))).toBeUndefined();
  });

  it("shows the whole face wherever it is, also in a space that only fits a third of the photo", () => {
    for (const shown of [1 / 3, 0.4, 0.5, 0.75])
      for (let left = 0; left <= 0.8; left += 0.05) {
        const at = parseInt(keepInView(make(1, { face: [left, 0.4, 0.2, 0.2] }))!) / 100;
        const from = at * (1 - shown);
        expect(left, `${left} in ${shown}`).toBeGreaterThanOrEqual(from - 0.01);
        expect(left + 0.2, `${left} in ${shown}`).toBeLessThanOrEqual(from + shown + 0.01);
      }
  });
});

it("spreads photos so the first few come from all over, and loses none", () => {
  const all = Array.from({ length: 16 }, (_, i) => i);
  expect(spread(all).slice(0, 4)).toEqual([0, 8, 4, 12]);
  expect([...spread(all)].sort((a, b) => a - b)).toEqual(all);
});

it("names a photo for someone who can't see it, by what it says first and its file last", () => {
  const trip = { parts: [{ id: 3, name: "Harbor" }], who: [{ id: 7, name: "Ana" }, { id: 8, name: "Leo" }] } as unknown as Parameters<typeof photoName>[1];
  const item = make(1, { taken: "2026-05-01T09:30:00", part: 3, who: [7] });
  expect(photoName(item, trip)).toBe(`Photo, Fri 1 May 09:30, Harbor, with Ana, ${item.file}`);
  expect(photoName(item, trip, false)).toBe("Photo, Fri 1 May 09:30, Harbor, with Ana");
  expect(photoName(make(2, { kind: "video", taken: null }))).toBe(`Video, ${make(2).file}`);
});
