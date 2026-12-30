/** Cameras whose clock was wrong, and what putting one right does. `backend/media/clock.py` has the last word. */
import type { Item } from "./api";
import { count } from "./format";

/** One camera of a trip. `seconds` is how much later its photos were taken than it says, 0 when the owner said it's right, and nothing when they said nothing. */
export type Camera = {
  /** Any photo of it, which is how it's named. */ photo: number;
  /** Nothing for files that don't name their camera. */ name: string;
  /** The end of its serial number, only where the trip has several of the model. */ number: string;
  /** Where files without a camera came from. */ source: string;
  ids: number[];
  seconds: number | null;
  since: string | null;
  until: string | null;
  /** How far off it looks. Without seconds only its date is surely wrong. */ hint: { seconds: number | null } | null;
};
export type ClocksAnswer = { cameras: Camera[]; /** How many photos have another time now. */ moved: number };
/** What the trip page says about the first clock that looks wrong. */
export type ClockHint = { photo: number; name: string; seconds: number | null };
export type Correction = { seconds: number; since: string | null; until: string | null };

/** Times have no zone, so they're counted as if they were in one without summer time. Browsers don't agree on more than three decimals. */
const read = (taken: string) => Date.parse(`${taken.slice(0, 23)}Z`);
const write = (ms: number) => new Date(ms).toISOString().slice(0, -1);
export const later = (taken: string, seconds: number) => write(read(taken) + seconds * 1000);

type Timed = Pick<Item, "id" | "taken" | "shift">;
/** The time in the file. */
export const saidAt = (m: Timed) => later(m.taken!, -m.shift);
/** The time it would get, by the day its camera said. */
export function correctedAt(m: Timed, { seconds, since, until }: Correction) {
  const said = saidAt(m);
  const day = said.slice(0, 10);
  return (since && day < since) || (until && day > until) ? said : later(said, seconds);
}

/** How far off the camera was, when these two were taken at the same moment. */
export const between = (own: Timed, other: Timed) => Math.round((read(other.taken!) - read(saidAt(own))) / 1000);

/** "1 day 3 h later", "12 min 5 s earlier". Nothing when it's no time at all. */
export function apart(seconds: number) {
  const all = Math.abs(seconds);
  const [d, h, m, s] = [Math.floor(all / 86400), Math.floor(all / 3600) % 24, Math.floor(all / 60) % 60, all % 60];
  const words = [d && count(d, "day"), h && `${h} h`, m && `${m} min`, s && `${s} s`].filter(Boolean).join(" ");
  return words && `${words} ${seconds < 0 ? "earlier" : "later"}`;
}

/** What to call a camera in a list or a sentence. */
export const cameraName = ({ name, number, source }: Pick<Camera, "name" | "number" | "source">) => (name ? [name, number && `ending in ${number}`].filter(Boolean).join(" ") : `Files without a camera's name${source && `, ${source}`}`);

/** The other photo that was taken nearest to a time. */
export function nearest<T extends Timed>(items: T[], at: string): T | undefined {
  const to = read(at);
  let best: T | undefined;
  for (const m of items) if (!best || Math.abs(read(m.taken!) - to) < Math.abs(read(best.taken!) - to)) best = m;
  return best;
}

/** A day at a time, in order. */
export function daysOf<T>(items: T[], timeOf: (m: T) => string): [day: string, items: T[]][] {
  const days = new Map<string, T[]>();
  for (const m of items) {
    const day = timeOf(m).slice(0, 10);
    const all = days.get(day);
    if (all) all.push(m);
    else days.set(day, [m]);
  }
  return [...days].sort(([a], [b]) => (a < b ? -1 : 1));
}

export type Placed<T> = { item: T; at: string; own: boolean };
export type Preview<T> = { moved: number; first: { item: T; was: string; now: string }; last: { item: T; was: string; now: string }; /** A few of all cameras, in the order they'd have. */ near: Placed<T>[]; /** Photos of this camera on a day when another one was used too, before and after. */ shared: [before: number, after: number] };

/** What would change. `around` is a photo to show with its new neighbours. Without it, it's where the cameras take turns the most. */
export function preview<T extends Timed>(own: T[], others: T[], correction: Correction, around?: number, few = 7): Preview<T> | undefined {
  if (!own.length) return;
  const placed = own.map((item) => ({ item, at: correctedAt(item, correction), own: true }));
  const all: Placed<T>[] = [...placed, ...others.map((item) => ({ item, at: item.taken!, own: false }))].sort((a, b) => (a.at < b.at ? -1 : a.at > b.at ? 1 : a.item.id - b.item.id));
  const starts = Math.max(0, all.length - few);
  let from = 0;
  const at = around === undefined ? -1 : all.findIndex((p) => p.item.id === around);
  if (at >= 0) from = Math.min(starts, Math.max(0, at - Math.floor(few / 2)));
  else {
    const turns = (i: number) => Number(i > 0 && i < all.length && all[i].own !== all[i - 1].own);
    let now = 0;
    for (let i = 1; i < few; i++) now += turns(i);
    for (let i = 1, most = now; i <= starts; i++) {
      now += turns(i + few - 1) - turns(i);
      if (now > most) [most, from] = [now, i];
    }
  }
  const days = new Set(others.map((m) => m.taken!.slice(0, 10)));
  const sharing = (times: string[]) => times.filter((t) => days.has(t.slice(0, 10))).length;
  const ends = ({ item, at: now }: Placed<T>) => ({ item, was: later(item.taken!, 0), now });
  const inOrder = placed.filter((p) => p.at !== later(p.item.taken!, 0)).sort((a, b) => (saidAt(a.item) < saidAt(b.item) ? -1 : 1));
  const shown = inOrder.length ? inOrder : placed;
  return { moved: inOrder.length, first: ends(shown[0]), last: ends(shown.at(-1)!), near: all.slice(from, from + few), shared: [sharing(own.map((m) => m.taken!)), sharing(placed.map((p) => p.at))] };
}
