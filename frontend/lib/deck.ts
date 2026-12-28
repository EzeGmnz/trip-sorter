import type { Choice, Item } from "./api";
import { byOrder, ownVote, type Order } from "./media";

/** Where someone is while sorting. It starts again whenever the filter changes. */
export type Deck = {
  filter: string;
  /** Chosen since this deck started, so they don't come round again even if they still match. */
  passed: Set<number>;
  /**
   * Cards start at this photo and wrap around to the ones before it. It follows the one on screen, so
   * photos that are added meanwhile never take its place under someone's finger.
   */
  from?: Item;
  /** Just undone, so it goes on top whether or not it matches the filter. */
  back?: { id: number; choice?: Choice };
};

/** Starts on `keep` when it still matches, or else on the first photo without a choice. */
export function newDeck(filter: string, matching: Item[], me: number, keep?: Item): Deck {
  const shown = matching.filter((m) => !m.error);
  const fresh = shown.find((m) => ownVote(m, me) === null);
  return { filter, passed: new Set(), from: keep && shown.some((m) => m.id === keep.id) ? keep : (fresh ?? shown[0]) };
}

/** The cards left, top one first. `matching` is already filtered and in order. */
export function deal(matching: Item[], deck: Deck, me: number, order: Order, byId: Map<number, Item>): Item[] {
  // An item can lose its choice again elsewhere, and then it does come back.
  let cards = matching.filter((m) => !m.error && !(deck.passed.has(m.id) && ownVote(m, me) !== null));
  const { from } = deck;
  if (from) {
    const start = cards.findIndex((m) => byOrder[order](m, from) >= 0);
    if (start > 0) cards = [...cards.slice(start), ...cards.slice(0, start)];
  }
  const back = deck.back && byId.get(deck.back.id);
  return back ? [back, ...cards.filter((m) => m !== back)] : cards;
}

export function choose(deck: Deck, id: number, next?: Item): Deck {
  return { ...deck, passed: new Set(deck.passed).add(id), from: next, back: undefined };
}

/** The card to jump to from a place among all photos: the nearest one, or the next one when going somewhere. */
export function stop(items: Item[], cards: Item[], at: number, toward: -1 | 0 | 1 = 0): Item | undefined {
  const left = new Set(cards.map((m) => m.id));
  for (let away = 0; away < items.length; away++)
    for (const side of toward ? [toward] : [-1, 1]) {
      const item = items[at + side * away];
      if (item && left.has(item.id)) return item;
    }
}

/** Undoes a choice, with `next` still following. Without a choice, the photo comes back from a set that was settled elsewhere. */
export function takeBack(deck: Deck, id: number, choice?: Choice, next?: Item): Deck {
  const passed = new Set(deck.passed);
  passed.delete(id);
  return { ...deck, passed, from: next, back: { id, choice } };
}
