import { describe, expect, it } from "vitest";
import type { Choice, Item } from "@/lib/api";
import { choose, deal, newDeck, stop, takeBack, type Deck } from "@/lib/deck";
import { applyFilter, EVERYTHING, orderOf, similarGroups, TO_SORT, type Filter } from "@/lib/filter";
import { withChange } from "@/lib/media";
import { make } from "./make";

/** Sorts a pretend trip the way the screen does. */
function sorting(items: Item[], filter: Filter, keep?: number) {
  const matching = () => applyFilter(items, filter, { me: 1, similar: similarGroups(items) });
  let deck: Deck = newDeck(
    "",
    matching(),
    1,
    items.find((m) => m.id === keep),
  );
  const cards = () => deal(matching(), deck, 1, orderOf(filter), new Map(items.map((m) => [m.id, m]))).map((m) => m.id);
  const set = (id: number, choice: Choice | null) => (items = items.map((m) => (m.id === id ? withChange(m, 1, { choice }, true) : m)));
  return {
    cards,
    set,
    add: (...more: Item[]) => (items = [...items, ...more].sort((a, b) => a.id - b.id)),
    vote(choice: Choice) {
      const [id, next] = cards();
      const previous = items.find((m) => m.id === id)!.votes[1] ?? null;
      deck = choose(
        deck,
        id,
        items.find((m) => m.id === next),
      );
      set(id, choice);
      return () => {
        deck = takeBack(
          deck,
          id,
          choice,
          items.find((m) => m.id === cards()[0]),
        );
        set(id, previous);
      };
    },
    refilter(next: Filter) {
      const current = items.find((m) => m.id === cards()[0]);
      filter = next;
      deck = newDeck("", matching(), 1, current);
    },
  };
}

const voted = (id: number, choice: Choice) => make(id, { votes: { 1: choice } });

describe("sorting deck", () => {
  it("moves on after each choice and undoes in reverse", () => {
    const s = sorting(
      [1, 2, 3].map((id) => make(id)),
      TO_SORT,
    );
    const first = s.vote("album");
    const second = s.vote("reject");
    expect(s.cards()).toEqual([3]);
    second();
    expect(s.cards()).toEqual([2, 3]);
    first();
    expect(s.cards()).toEqual([1, 2, 3]);
  });

  it("lets a photo go once chosen, even when it still matches", () => {
    const s = sorting([make(1), voted(2, "maybe"), make(3)], { ...EVERYTHING, choice: ["todo", "maybe"] });
    const undo = s.vote("maybe");
    expect(s.cards()).toEqual([2, 3]);
    s.vote("maybe");
    expect(s.cards()).toEqual([3]);
    undo();
    expect(s.cards()).toEqual([1, 3]);
  });

  it("keeps the other cards in place while choices change", () => {
    const s = sorting([voted(1, "album"), voted(2, "album"), voted(3, "album")], { ...EVERYTHING, choice: ["album"] });
    const undo = s.vote("reject");
    expect(s.cards()).toEqual([2, 3]);
    s.vote("album");
    expect(s.cards()).toEqual([3]);
    undo();
    expect(s.cards()).toEqual([1, 3]);
  });

  it("starts on the first one without a choice, then wraps around", () => {
    const s = sorting([voted(1, "album"), voted(2, "album"), make(3), voted(4, "maybe")], EVERYTHING);
    expect(s.cards()).toEqual([3, 4, 1, 2]);
  });

  it("stays on the current photo when the filter still includes it", () => {
    const s = sorting([make(1), make(2), make(3, { kind: "video" }), make(4)], TO_SORT);
    s.vote("album");
    s.vote("album");
    s.refilter({ ...TO_SORT, type: ["video"] });
    expect(s.cards()).toEqual([3]);
    s.refilter(EVERYTHING);
    expect(s.cards()).toEqual([3, 4, 1, 2]);
  });

  it("starts over when the filter leaves the current photo out", () => {
    const s = sorting([make(1, { kind: "video" }), make(2), make(3, { kind: "video" })], TO_SORT, 2);
    expect(s.cards()).toEqual([2, 3, 1]);
    s.refilter({ ...TO_SORT, type: ["video"] });
    expect(s.cards()).toEqual([1, 3]);
  });

  it("shows what was undone even if the filter changed since", () => {
    const s = sorting([make(1), make(2, { kind: "video" })], TO_SORT);
    const undo = s.vote("album");
    s.refilter({ ...TO_SORT, type: ["video"] });
    undo();
    expect(s.cards()).toEqual([1, 2]);
    s.vote("reject");
    expect(s.cards()).toEqual([2]);
  });

  it("brings a photo back if its choice is cleared elsewhere", () => {
    const s = sorting([make(1), make(2)], TO_SORT);
    s.vote("album");
    s.set(1, null);
    // After the one on screen, which must not change under someone's finger.
    expect(s.cards()).toEqual([2, 1]);
  });

  it("keeps the photo on screen when others are added", () => {
    const s = sorting([make(5), make(7)], TO_SORT);
    s.add(make(1));
    expect(s.cards()).toEqual([5, 7, 1]);
    s.vote("album");
    s.add(make(6));
    expect(s.cards()).toEqual([7, 1, 6]);
    s.vote("album");
    s.vote("album");
    expect(s.cards()).toEqual([6]);
  });

  it("works from the newest too", () => {
    const s = sorting([make(1), make(2), make(3)], { ...TO_SORT, order: "newest" }, 2);
    expect(s.cards()).toEqual([2, 1, 3]);
    s.vote("album");
    expect(s.cards()).toEqual([1, 3]);
  });

  it("never deals a file that couldn't be opened", () => {
    expect(sorting([make(1, { error: "Damaged" }), make(2)], EVERYTHING).cards()).toEqual([2]);
  });
});

describe("jumping along the strip", () => {
  const items = [1, 2, 3, 4, 5].map((id) => make(id));
  const left = [items[0], items[2], items[4]];

  it("lands on the nearest photo that's still in the deck", () => {
    expect([0, 1, 2, 3, 4].map((at) => stop(items, left, at)?.id)).toEqual([1, 1, 3, 3, 5]);
    expect(stop(items, [], 2)).toBeUndefined();
  });

  it("steps past the ones that aren't", () => {
    expect(stop(items, left, 1, 1)?.id).toBe(3);
    expect(stop(items, left, 3, -1)?.id).toBe(3);
    expect(stop(items, left, 9, 1)).toBeUndefined();
  });
});
