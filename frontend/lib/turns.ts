import { useSyncExternalStore } from "react";
import type { Item } from "./api";

/** A photo shown turned before the Mac has made its new preview. */
export type Spin = {
  /** How it was before the first press, which is the preview that's still on screen. */
  item: Item;
  /** Quarter turns to the right since then. Fewer than none are to the left. */
  turns: number;
  /** Presses the Mac hasn't answered yet. */
  pending: number;
};

const spins = new Map<number, Spin>();
const listeners = new Set<() => void>();
const timers = new Map<number, ReturnType<typeof setTimeout>>();

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};

function set(id: number, spin?: Spin) {
  clearTimeout(timers.get(id));
  if (spin) spins.set(id, spin);
  else spins.delete(id);
  listeners.forEach((listener) => listener());
}

/** As long as a turn takes to show. */
export const TURN_TIME = 180;
/** The new preview is given up on after this, and shown whenever it does arrive. */
const PATIENCE = 8000;

export const spinOf = (id: number) => spins.get(id);
export const useSpin = (id: number) =>
  useSyncExternalStore(
    subscribe,
    () => spins.get(id),
    () => undefined,
  );

const signed = (turns: number) => (turns === 3 ? -1 : turns);

export function spin(items: Item[], turns: number) {
  for (const item of items) {
    const now = spins.get(item.id);
    set(item.id, { item: now?.item ?? item, turns: (now?.turns ?? 0) + signed(turns), pending: (now?.pending ?? 0) + 1 });
  }
}

/** The Mac answered one press. One that failed is turned back. */
export function settleSpin(ids: number[], turns: number, saved: boolean) {
  for (const id of ids) {
    const now = spins.get(id);
    if (!now) continue;
    const next = { ...now, pending: now.pending - 1, turns: saved ? now.turns : now.turns - signed(turns) };
    set(id, next);
    if (!next.pending)
      timers.set(
        id,
        setTimeout(() => set(id), next.turns ? PATIENCE : TURN_TIME),
      );
  }
}

/** The new preview is ready to take over. */
export const endSpin = (id: number) => set(id);

/** How much larger or smaller a photo gets when it's turned on its side to fit the same room. */
export function turnedScale({ w, h }: { w: number; h: number }, room: { w: number; h: number }, turns: number) {
  if (turns % 2 === 0 || !w || !h || !room.w || !room.h) return 1;
  return Math.min(room.w / h, room.h / w) / Math.min(room.w / w, room.h / h);
}
