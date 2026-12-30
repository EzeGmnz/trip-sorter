import { useSyncExternalStore } from "react";
import { nameOf } from "./hooks";
import { CHOICES } from "./media";
import type { Stood } from "./votes";

/** Choices from this phone that weren't taken because something newer was there. They stay listed until whoever made them has seen it. */
export type Missed = { file: string; chose: string; why: string };

const keyOf = (me: number) => `trip-sorter:missed:${me}`;
const NONE: Missed[] = [];
const listeners = new Set<() => void>();
let read: { raw: string | null; list: Missed[] } = { raw: null, list: NONE };

function get(me: number) {
  const raw = localStorage.getItem(keyOf(me));
  if (raw !== read.raw) read = { raw, list: raw ? (JSON.parse(raw) as Missed[]) : NONE };
  return read.list;
}

export function whyNot({ decided, newer, gone }: Pick<Stood, "decided" | "newer" | "gone">, me: number) {
  if (gone) return "it isn't in the trip anymore";
  if (decided && decided.by !== me) return `${nameOf(decided.by)} chose ${CHOICES[decided.choice].label}`;
  const choice = decided?.choice ?? newer;
  return choice ? `you chose ${CHOICES[choice].label} on another device` : "you cleared your choice on another device";
}

export function addMissed(me: number, stood: Stood[]) {
  const more = stood.map((s): Missed => ({ file: s.change.file ?? "A photo", chose: s.change.choice ? CHOICES[s.change.choice].label : "No choice", why: whyNot(s, me) }));
  localStorage.setItem(keyOf(me), JSON.stringify([...get(me), ...more]));
  listeners.forEach((listener) => listener());
}

export function clearMissed(me: number) {
  localStorage.removeItem(keyOf(me));
  listeners.forEach((listener) => listener());
}

export const useMissed = (me: number) =>
  useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    () => get(me),
    () => NONE,
  );
