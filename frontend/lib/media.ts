import { type Choice, type Item, type Trip } from "./api";

export const CHOICES: Record<Choice, { label: string; hint: string }> = {
  reject: { label: "No", hint: "left" },
  maybe: { label: "Not sure", hint: "down" },
  share: { label: "Share", hint: "up" },
  album: { label: "Album", hint: "right" },
};
export const CHOICE_ORDER: Choice[] = ["reject", "maybe", "share", "album"];

const compare = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);
export const byTime = (a: Item, b: Item) => compare(a.taken ?? "", b.taken ?? "") || compare(a.file, b.file) || a.id - b.id;

export const ORDERS = { oldest: "Oldest first", newest: "Newest first", soft: "Least sharp first" };
export type Order = keyof typeof ORDERS;

/** Videos have no sharpness, so they come after every photo. */
export const byOrder: Record<Order, (a: Item, b: Item) => number> = {
  oldest: byTime,
  newest: (a, b) => byTime(b, a),
  soft: (a, b) => (a.sharp ?? Infinity) - (b.sharp ?? Infinity) || byTime(a, b),
};

export const dayOf = (item: Item) => (item.error || !item.taken ? "" : item.taken.slice(0, 10));

export const ownVote = (item: Item, me: number): Choice | null => item.votes[me] ?? null;

export const otherVotes = (item: Item, me: number) => Object.entries(item.votes).filter(([person]) => Number(person) !== me);

export function disagree(item: Item, me: number) {
  const mine = ownVote(item, me);
  return mine !== null && otherVotes(item, me).some(([, choice]) => choice !== mine);
}

export type Counts = Record<Choice | "todo" | "unreadable" | "total", number>;

export function countChoices(items: Item[], me: number): Counts {
  const counts: Counts = { todo: 0, share: 0, album: 0, maybe: 0, reject: 0, unreadable: 0, total: 0 };
  for (const item of items) {
    if (item.error) counts.unreadable += 1;
    else {
      counts.total += 1;
      counts[ownVote(item, me) ?? "todo"] += 1;
    }
  }
  return counts;
}

/** Without a vote of their own, only the owner may see what others chose. */
export function withVote(item: Item, me: number, choice: Choice | null, owner: boolean): Item {
  if (choice) return { ...item, votes: { ...item.votes, [me]: choice } };
  return { ...item, votes: owner ? Object.fromEntries(otherVotes(item, me)) : {} };
}

export type Group = { id: number; items: Item[]; resolved: boolean };

/** The owner settles a group for the trip. For anyone else it's settled once they've said yes or no to every shot. */
export function groupsOf(items: Item[], settled: Record<string, boolean>, me: number, owner: boolean): Group[] {
  const groups = new Map<number, Item[]>();
  for (const item of items) {
    if (item.group === null || item.error) continue;
    groups.set(item.group, [...(groups.get(item.group) ?? []), item]);
  }
  return [...groups]
    .filter(([, members]) => members.length > 1)
    .map(([id, members]) => ({ id, items: members, resolved: owner ? !!settled[id] : members.every((m) => ![null, "maybe"].includes(ownVote(m, me))) }));
}

/** Settling a set of similar shots takes one step instead of a swipe for each. */
export const swipesSaved = (groups: Group[], me: number) =>
  groups.filter((g) => !g.resolved).reduce((sum, g) => sum + Math.max(0, g.items.filter((m) => ownVote(m, me) === null).length - 1), 0);

const sameValue = (a: unknown, b: unknown) => a === b || (typeof a === "object" && typeof b === "object" && JSON.stringify(a) === JSON.stringify(b));
const sameItem = (a: Item, b: Item) => (Object.keys(b) as (keyof Item)[]).every((key) => sameValue(a[key], b[key]));

/** A list asked for before a photo was turned can arrive after it, and must not turn it back. */
const newest = (old: Item, m: Item): Item =>
  old.v > m.v ? { ...m, v: old.v, w: old.w, h: old.h, o: old.o, face: old.face, faces: old.faces, soft: old.soft, guessed: old.guessed, unsure: old.unsure, frame: old.frame } : m;

/** Keeps the items that didn't change, so a refresh only redraws what did. */
export function reuseItems(before: Item[], after: Item[]): Item[] {
  const known = new Map(before.map((m) => [m.id, m]));
  const merged = after.map((m) => {
    const old = known.get(m.id);
    if (!old) return m;
    const now = newest(old, m);
    return sameItem(old, now) ? old : now;
  });
  return merged.length === before.length && merged.every((m, i) => m === before[i]) ? before : merged;
}

/** A few photos that stand for the trip: chosen ones first, spread over the days, one from each set of similar shots. */
export function highlights(items: Item[], me: number, wanted: number): Item[] {
  const seen = new Set<number>();
  const usable = items.filter((m) => {
    if (m.kind !== "photo" || m.error || !m.w || !m.h || ownVote(m, me) === "reject") return false;
    if (m.group === null) return true;
    if (seen.has(m.group)) return false;
    seen.add(m.group);
    return true;
  });
  const chosen: Item[] = [];
  for (const choice of ["share", "album", null, "maybe"] as const) {
    const pool = usable.filter((m) => ownVote(m, me) === choice);
    const take = Math.min(wanted - chosen.length, pool.length);
    for (let i = 0; i < take; i++) chosen.push(pool[Math.floor(((i + 0.5) * pool.length) / take)]);
  }
  return chosen.sort(byTime);
}

export function sharpest(items: Item[]): number | null {
  const rated = items.filter((i) => i.sharp !== null).sort((a, b) => b.sharp! - a.sharp!);
  return rated.length > 1 && rated[0].sharp! > rated[1].sharp! ? rated[0].id : null;
}

export function byDay(items: Item[]): { day: string; items: Item[] }[] {
  const days: { day: string; items: Item[] }[] = [];
  for (const item of items) {
    const day = dayOf(item);
    const last = days.at(-1);
    if (last?.day === day) last.items.push(item);
    else days.push({ day, items: [item] });
  }
  return days;
}

/** Photos whose folders would come out differently if the trip were finished again. */
export function changedSince(items: Item[], sources: Trip["sources"], me: number): Item[] {
  const managed = new Set(sources.filter((s) => s.managed).map((s) => s.id));
  return items.filter((item) => {
    if (!item.made || item.error) return false;
    const vote = ownVote(item, me);
    const kept = vote === "share" || vote === "album";
    const now = kept || (vote === "reject" && managed.has(item.source)) ? vote : "";
    return now !== item.made[0] || (kept && (item.o !== item.made[1] || item.frame !== item.made[2]));
  });
}

export type FinishPlan = { album: number; feedAndStories: number; shareVideos: number; inGoogle: number; rejectsMoved: number; rejectsLeft: number };

/** What the Mac does with the owner's choices when the trip is finished. */
export function finishPlan(items: Item[], sources: Trip["sources"], me: number): FinishPlan {
  const plan: FinishPlan = { album: 0, feedAndStories: 0, shareVideos: 0, inGoogle: 0, rejectsMoved: 0, rejectsLeft: 0 };
  const byId = new Map(sources.map((s) => [s.id, s]));
  for (const item of items) {
    const vote = ownVote(item, me);
    const source = byId.get(item.source);
    if (vote === "reject") plan[source?.managed ? "rejectsMoved" : "rejectsLeft"] += 1;
    if (item.error || (vote !== "share" && vote !== "album")) continue;
    if (vote === "album" && item.frame === null && (source?.kind === "takeout" || source?.kind === "google")) plan.inGoogle += 1;
    else plan.album += 1;
    if (vote === "share") plan[item.kind === "video" ? "shareVideos" : "feedAndStories"] += 1;
  }
  return plan;
}
