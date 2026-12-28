import type { SetUndo } from "./api";

/**
 * Sets of similar shots get new numbers when photos are added to them. Given the sets there are now, in order,
 * and the ones still to do, this finds someone's place again. Nothing when the list is still right.
 */
export function reseat(list: number[], at: number, sets: number[], todo: number[]): { list: number[]; at: number } | null {
  if (list.every((id) => sets.includes(id)) && todo.every((id) => list.includes(id))) return null;
  const next = sets.filter((id) => list.includes(id) || todo.includes(id));
  if (next.includes(list[at])) return { list: next, at: next.indexOf(list[at]) };
  const added = next.findIndex((id) => !list.includes(id));
  if (at >= list.length) return { list: next, at: added < 0 ? next.length : added };
  // The set on screen changed, so what's in its place now is what it became.
  const before = list.slice(0, at).findLast((id) => next.includes(id));
  return { list: next, at: before === undefined ? 0 : next.indexOf(before) + 1 };
}

export type Settled = { group: number; undo: SetUndo; at: number };

const waiting = new Map<number, Settled>();

/** Keeps a set that was settled on a detour from sorting, so Undo there can reach it. */
export const leaveSettled = (trip: number, set: Settled) => void waiting.set(trip, set);

/** Hands over the set that was left, if there is one. */
export function collectSettled(trip: number, take: (set: Settled) => void) {
  const set = waiting.get(trip);
  if (!set) return;
  waiting.delete(trip);
  take(set);
}
