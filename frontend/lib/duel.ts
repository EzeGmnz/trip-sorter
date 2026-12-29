import type { Outcome } from "./compare";

type Size = { w: number; h: number };

/**
 * Going through a set of similar shots two at a time. The one that's kept stays and meets the next.
 * Nothing here is saved: `marks` is what would be, and can still change.
 */
export type Duel = { ids: number[]; marks: Record<number, boolean>; pair: [number | null, number | null]; next: number };

/** Shots that all have a mark already go straight to the result. */
export function startDuel(ids: number[], marks: Record<number, boolean> = {}): Duel {
  if (ids.every((id) => id in marks)) return { ids, marks, pair: [null, null], next: ids.length };
  return { ids, marks, pair: [ids[0], ids[1] ?? null], next: Math.min(2, ids.length) };
}

export const isOver = ({ pair }: Duel) => pair[0] === null && pair[1] === null;

/** With a single photo, any way of keeping it is the same. */
export function play(duel: Duel, outcome: Outcome): Duel {
  const [a, b] = duel.pair;
  const alone = a === null || b === null;
  const keeps = (first: boolean) => outcome === "both" || (alone ? outcome !== "neither" : outcome === (first ? "first" : "second"));
  const marks = { ...duel.marks };
  if (a !== null) marks[a] = keeps(true);
  if (b !== null) marks[b] = keeps(false);
  let { next } = duel;
  const take = () => duel.ids[next++] ?? null;
  // Whoever stays keeps its place on screen. After keeping both, the later shot goes on.
  let pair: Duel["pair"] = [null, null];
  if (next < duel.ids.length) pair = alone || outcome === "neither" ? [take(), take()] : outcome === "first" ? [a, take()] : [take(), b];
  return { ...duel, marks, pair, next: Math.min(next, duel.ids.length) };
}

export const mark = (duel: Duel, id: number, keep: boolean): Duel => ({ ...duel, marks: { ...duel.marks, [id]: keep } });

export const keptIn = ({ ids, marks }: Duel) => ids.filter((id) => marks[id]);

const fitted = (photo: Size, w: number, h: number) => {
  const scale = Math.max(0, Math.min(w / (photo.w || 1), h / (photo.h || 1)));
  return photo.w * photo.h * scale * scale;
};

/** Whether two photos look larger next to each other or one above the other. `bar` is the height under each. */
export function arrange(photos: Size[], room: Size, bar: number): "row" | "column" {
  const area = (w: number, h: number) => photos.reduce((sum, p) => sum + fitted(p, w, h), 0);
  return area(room.w / 2, room.h - bar) > area(room.w, room.h / 2 - bar) ? "row" : "column";
}

/** What saving would do, in a few words. */
export const describeResult = (keep: number, reject: number) => (!keep ? `Reject all ${reject}` : reject ? `Keep ${keep}, reject ${reject}` : `Keep all ${keep}`);
