import { describe, expect, it } from "vitest";
import type { Choice, Decided, Item } from "@/lib/api";
import { choose, deal, holding, newDeck, type Deck } from "@/lib/deck";
import { applyFilter, similarGroups, TO_SORT } from "@/lib/filter";
import { byTime, changedSince, choosing, countChoices, decision, differs, finishPlan, groupsOf, opinions, reuseItems, swipesSaved, undoing, untouched, withChange } from "@/lib/media";
import { make } from "./make";

const ME = 1;
const OTHER = 2;
const by = (person: number, choice: Choice, tag = `t${person}`): Decided => ({ choice, by: person, tag });
const open = (id: number, changes: Partial<Item> = {}) => make(id, { decided: null, stuck: false, ...changes });

describe("what was decided", () => {
  it("is each person's own vote when everyone reviews everything", () => {
    const item = make(1, { votes: { 1: "album", 2: "reject" } });
    expect([decision(item, ME), decision(item, OTHER), decision(item, 3)]).toEqual(["album", "reject", null]);
    expect(opinions(item, ME)).toEqual([[2, "reject"]]);
  });

  it("is the same for everyone in a split deck, whatever they voted", () => {
    const item = open(1, { votes: { 1: "album" }, decided: by(OTHER, "reject") });
    expect([decision(item, ME), decision(item, OTHER)]).toEqual(["reject", "reject"]);
    expect([opinions(item, ME), opinions(item, OTHER)]).toEqual([[[2, "reject"]], []]);
  });

  it("isn't settled by Not sure, which only takes it off your own hands", () => {
    const item = open(1, { votes: { 1: "maybe" } });
    expect([decision(item, ME), decision(item, OTHER)]).toEqual(["maybe", null]);
    expect(decision(open(1, { stuck: true }), 3)).toBe("maybe");
  });

  it("is what counts, makes folders and settles sets", () => {
    const source = { id: 1, kind: "card" as const, label: "", managed: true, count: 3, problems: [] };
    const items = [open(1, { decided: by(OTHER, "share"), group: 4, made: ["share", 1, null, ""] }), open(2, { votes: { 1: "album" }, decided: by(OTHER, "reject"), group: 4, made: ["album", 1, null, ""] }), open(3)];
    expect(countChoices(items, ME)).toMatchObject({ share: 1, reject: 1, album: 0, todo: 1 });
    expect(finishPlan(items, [source], ME)).toMatchObject({ album: 1, rejectsMoved: 1 });
    expect(changedSince(items, [source], ME).map((m) => m.id)).toEqual([2]);
    expect(groupsOf(items, { 4: false }, ME, true)[0].resolved).toBe(true);
  });
});

describe("a choice in a split deck", () => {
  it("shows at once, and never over somebody else's", () => {
    const { change } = choosing(open(1), ME, "album");
    expect(withChange(open(1), ME, change, true).decided).toMatchObject({ choice: "album", by: ME });
    const theirs = open(1, { decided: by(OTHER, "reject") });
    expect(withChange(theirs, ME, change, true).decided).toEqual(theirs.decided);
  });

  it("replaces a decision only on purpose, and undo brings that one back", () => {
    const item = open(1, { decided: by(OTHER, "reject") });
    const { step, change } = choosing(item, ME, "album", item.decided!.tag);
    const changed = withChange(item, ME, change, true);
    expect(changed.decided).toMatchObject({ choice: "album", by: ME });
    expect(untouched(changed, step)).toBe(true);
    expect(withChange(changed, ME, undoing(step), true).decided).toEqual(item.decided);
  });

  it("agrees without taking the decision over", () => {
    const item = open(1, { decided: by(OTHER, "reject") });
    expect([differs(item, ME, "reject"), differs(item, OTHER, "reject")]).toEqual([true, false]);
    const { step, change } = choosing(item, ME, "reject", item.decided!.tag);
    const agreed = withChange(item, ME, change, true);
    expect([agreed.decided, agreed.votes]).toEqual([item.decided, { 1: "reject" }]);
    expect(differs(agreed, ME, "reject")).toBe(false);
    expect(untouched(agreed, step)).toBe(true);
  });

  it("can't be undone over a newer choice of one's own from another device", () => {
    const { step } = choosing(open(1, { votes: { 1: "album" }, decided: by(ME, "album", "t0") }), ME, "reject", "t0");
    const now = open(1, { votes: { 1: "share" }, decided: by(ME, "share", "t2") });
    expect(withChange(now, ME, undoing(step), true).decided).toEqual(now.decided);
    expect([undoing(step).from, undoing({ ...step, choice: null }).from]).toEqual([undefined, null]);
  });

  it("can't be undone once someone changed it", () => {
    const { step } = choosing(open(1), ME, "album");
    expect(untouched(open(1, { decided: by(OTHER, "reject", "later") }), step)).toBe(false);
  });

  it("waits for the owner once two people aren't sure", () => {
    const { change } = choosing(open(1), ME, "maybe");
    expect(withChange(open(1), ME, change, true).stuck).toBe(false);
    expect(withChange(open(1, { votes: { 2: "maybe" } }), ME, change, true).stuck).toBe(true);
  });
});

it("no again to a photo someone else kept counts, although nothing else changes", () => {
  const item = open(1, { votes: { [ME]: "reject", [OTHER]: "album" }, decided: by(ME, "reject"), rescued: true });
  expect([differs(item, ME, "reject"), differs({ ...item, rescued: false }, ME, "reject")]).toEqual([true, false]);
  expect(withChange(item, ME, { choice: "reject" }, true).rescued).toBe(false);
  // Keeping it says nothing against whoever kept it, and only the owner ever hears of this.
  expect(withChange(item, ME, { choice: "album" }, true).rescued).toBe(true);
  expect(withChange(item, OTHER, { choice: "reject" }, false).rescued).toBe(true);
});

it("a set in a split deck is only done once each photo is decided, whatever was settled before", () => {
  const items = [open(1, { group: 4, decided: by(OTHER, "album") }), open(2, { group: 4 })];
  const groups = groupsOf(items, { 4: true }, ME, true);
  expect([groups[0].resolved, swipesSaved(groups, ME)]).toEqual([false, 0]);
  // Two kept isn't the owner's to look at again: each was somebody's choice.
  items[1] = { ...items[1], decided: by(ME, "share") };
  expect(groupsOf(items, {}, ME, true)[0].resolved).toBe(true);
});

it("going back to everyone's own choices forgets who decided", () => {
  const before = [open(1, { decided: by(OTHER, "album") })];
  expect(reuseItems(before, [make(1)])).toEqual([make(1)]);
});

describe("dealing a split deck", () => {
  const play = (items: Item[], others: number[] = []) => {
    const matching = applyFilter(items, TO_SORT, { me: ME, similar: similarGroups(items) });
    const byId = new Map(items.map((m) => [m.id, m]));
    return { matching, byId, others: new Set(others), first: newDeck("", matching, ME, undefined, new Set(others)) };
  };
  const cards = (items: Item[], deck: Deck, others: number[] = []) => {
    const p = play(items, others);
    return deal(p.matching, deck, ME, byTime, p.byId, p.others).map((m) => m.id);
  };

  it("starts past the photos someone else is on", () => {
    const items = [1, 2, 3, 4].map((id) => open(id));
    const { first } = play(items, [1, 2]);
    expect(cards(items, first, [1, 2])).toEqual([3, 4]);
    // They left, so theirs come round again.
    expect(cards(items, first)).toEqual([3, 4, 1, 2]);
  });

  it("keeps the photo on screen when someone else decides or takes it", () => {
    const items = [1, 2, 3].map((id) => open(id));
    const { first } = play(items);
    const after = items.map((m) => (m.id < 3 ? { ...m, decided: by(OTHER, "album") } : m));
    expect(cards(after, first)).toEqual([1, 3]);
    expect(cards(items, first, [1, 2])).toEqual([1, 3]);
    // Once passed, it's gone.
    expect(cards(after, choose(first, 1, items[2]))).toEqual([3]);
  });

  it("keeps a set of similar shots with whoever started it", () => {
    const items = [open(1, { group: 7 }), open(2), open(3), open(4), open(5, { group: 7 })];
    const { first, byId, matching } = play(items);
    const left = deal(matching, first, ME, byTime, byId);
    expect(holding(left, first, ME, byId, 1)).toEqual([1, 2]);
    const next = choose(first, 1, items[1]);
    const voted = items.with(0, { ...items[0], decided: by(ME, "album") });
    const p = play(voted);
    expect(holding(deal(p.matching, next, ME, byTime, p.byId), next, ME, p.byId, 1)).toEqual([2, 3, 5]);
  });
});
