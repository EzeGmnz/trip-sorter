import type { Choice, Item } from "./api";
import { byTime, ownVote } from "./media";

/** Where someone is while sorting. It starts again whenever the filter changes. */
export type Deck = {
  filter: string;
  /** Chosen since this deck started, so they don't come round again even if they still match. */
  passed: Set<number>;
  /** Cards start at this photo and wrap around to the ones before it. */
  from?: Item;
  /** Just undone, so it goes on top whether or not it matches the filter. */
  back?: { id: number; choice: Choice };
};

/** Starts on `keep` when it still matches, or else on the first photo without a choice. */
export function newDeck(filter: string, matching: Item[], me: number, keep?: Item): Deck {
  const shown = matching.filter((m) => !m.error);
  const fresh = shown.find((m) => ownVote(m, me) === null);
  return { filter, passed: new Set(), from: keep && shown.some((m) => m.id === keep.id) ? keep : fresh !== shown[0] ? fresh : undefined };
}

/** The cards left, top one first. `matching` is already filtered and in order. */
export function deal(matching: Item[], deck: Deck, me: number, newest: boolean, byId: Map<number, Item>): Item[] {
  // An item can lose its choice again elsewhere, and then it does come back.
  let cards = matching.filter((m) => !m.error && !(deck.passed.has(m.id) && ownVote(m, me) !== null));
  const { from } = deck;
  if (from) {
    const start = cards.findIndex((m) => (newest ? byTime(m, from) <= 0 : byTime(m, from) >= 0));
    if (start > 0) cards = [...cards.slice(start), ...cards.slice(0, start)];
  }
  const back = deck.back && byId.get(deck.back.id);
  return back ? [back, ...cards.filter((m) => m !== back)] : cards;
}

export function choose(deck: Deck, id: number): Deck {
  return { ...deck, passed: new Set(deck.passed).add(id), back: undefined };
}

export function takeBack(deck: Deck, id: number, choice: Choice): Deck {
  const passed = new Set(deck.passed);
  passed.delete(id);
  return { ...deck, passed, back: { id, choice } };
}
