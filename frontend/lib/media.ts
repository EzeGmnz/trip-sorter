import type { Choice, Decided, Item, Trip } from "./api";
import { clock, inWords, shortDay } from "./format";

export const CHOICES: Record<Choice, { label: string; hint: string }> = {
  reject: { label: "No", hint: "left" },
  maybe: { label: "Not sure", hint: "down" },
  share: { label: "Share", hint: "up" },
  album: { label: "Album", hint: "right" },
};
export const CHOICE_ORDER: Choice[] = ["reject", "maybe", "share", "album"];

const compare = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);
export const byTime = (a: Item, b: Item) => compare(a.taken ?? "", b.taken ?? "") || compare(a.file, b.file) || a.id - b.id;

export const ORDERS = { oldest: "Oldest first", newest: "Newest first", soft: "Least sharp first", best: "Best match first" };
export type Order = keyof typeof ORDERS;

/** Videos have no sharpness, so they come after every photo. */
export const byOrder: Record<Exclude<Order, "best">, (a: Item, b: Item) => number> = {
  oldest: byTime,
  newest: (a, b) => byTime(b, a),
  soft: (a, b) => (a.sharp ?? Infinity) - (b.sharp ?? Infinity) || byTime(a, b),
};

export const dayOf = (item: Item) => (item.error || !item.taken ? "" : item.taken.slice(0, 10));

/** Which photo it is for someone who can't see it: when it was taken, where and who's in it. The name of the file says the least, so it's last. */
export function photoName(item: Item, trip?: Pick<Trip, "parts" | "who">, file = true) {
  const who = (trip?.who ?? []).filter((p) => item.who.includes(p.id)).map((p) => p.name);
  return [
    item.kind === "video" ? "Video" : "Photo",
    dayOf(item) && `${shortDay(dayOf(item), true)} ${clock(item.taken)}`,
    trip?.parts.find((p) => p.id === item.part)?.name,
    who.length > 0 && `with ${inWords(who)}`,
    file && item.file,
  ]
    .filter(Boolean)
    .join(", ");
}

export const ownVote = (item: Item, me: number): Choice | null => item.votes[me] ?? null;

/** Two people not being sure is as far as a split deck goes on its own. */
const ENOUGH = 2;

/**
 * What was decided for this photo, as far as this person is concerned. Everything that shows, counts or filters choices
 * asks this. In a split deck that's the shared decision, or their own Not sure while it waits for someone else.
 */
export function decision(item: Item, me: number): Choice | null {
  if (item.decided === undefined) return ownVote(item, me);
  return item.decided?.choice ?? (item.stuck || ownVote(item, me) === "maybe" ? "maybe" : null);
}

export const isKept = (choice: Choice | null | undefined) => choice === "album" || choice === "share";

/** What others chose, to show next to this person's choice. */
export function opinions(item: Item, me: number): [person: number, choice: Choice][] {
  if (item.decided) return item.decided.by === me ? [] : [[item.decided.by, item.decided.choice]];
  return otherVotes(item, me).map(([person, choice]) => [Number(person), choice]);
}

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
      counts[decision(item, me) ?? "todo"] += 1;
    }
  }
  return counts;
}

/** A choice on its way to the Mac. */
export type Change = {
  choice: Choice | null;
  /** Names this decision. For an undo, the decision it goes back to. */
  tag?: string | null;
  /** The decisions it may replace, because whoever made it saw them. */
  seen?: string[];
  undo?: true;
  /** The vote there was before this, or before the first of several that waited together. An undo tells the Mac if what it takes back may never have got there. */
  from?: Choice | null;
  /** What was decided before. Only shown until the Mac answers. */
  back?: Decided | null;
  /** The own vote it was made over. The Mac hears it for a choice that waited away from it, and keeps one that was made since. */
  saw?: { choice: Choice | null; tag: string; rescued?: true };
  /** What the photo is called, to say it if the choice comes too late. */
  file?: string;
};
/** A choice that was made, with what it takes to undo it. */
export type Step = { id: number; choice: Choice | null; previous: Choice | null; tag: string; back?: Decided | null; file?: string };

// Phones open the app over plain HTTP, where randomUUID doesn't exist.
const newTag = () => Array.from(crypto.getRandomValues(new Uint8Array(9)), (n) => n.toString(16).padStart(2, "0")).join("");

/** Chooses for a photo. `seen` names the decision this replaces on purpose. Without it, one that's there stands. */
export function choosing(item: Item, me: number, choice: Choice | null, seen?: string): { step: Step; change: Change } {
  const [tag, from] = [newTag(), ownVote(item, me)];
  return {
    step: { id: item.id, choice, previous: from, tag, back: item.decided, file: item.file },
    change: { choice, tag, ...(seen && { seen: [seen] }), from, back: item.decided, saw: { choice: from, tag: from ? item.mine : "", ...(item.rescued && { rescued: true }) }, file: item.file },
  };
}

/** Clearing a vote leaves nothing there with a name, so then the undo says so. */
export const undoing = ({ choice, previous, tag, back, file }: Step): Change => ({ choice: previous, tag: back?.tag ?? null, seen: [tag], undo: true, ...(choice === null && { from: null }), back, saw: { choice, tag: choice ? tag : "" }, file });

/** Whether nobody else changed a photo's decision since this step. */
export function untouched(item: Item, { tag, back }: Step) {
  if (item.decided === undefined) return true;
  const now = item.decided?.tag ?? null;
  return now === tag || now === (back?.tag ?? null);
}

/** Whether choosing this would change anything. Agreeing with someone else's decision does, because it's a vote, and so does saying no again to what they kept. */
export const differs = (item: Item, me: number, choice: Choice | null) => decision(item, me) !== choice || (!!item.rescued && choice === "reject") || (!!item.decided && item.decided.by !== me && ownVote(item, me) !== choice);

/** What the Mac will make of a change. It follows the same rules there. */
function decidedAfter(now: Decided | null, me: number, { choice, tag, seen = [], undo, back }: Change): Decided | null {
  if (undo) return now && (now.by !== me || (now.tag !== tag && !seen.includes(now.tag))) ? now : (back ?? null);
  if (now && now.tag !== tag && !seen.includes(now.tag)) return now;
  if (choice && choice !== "maybe") return now?.choice === choice ? now : { choice, by: me, tag: tag ?? "" };
  return now && choice === null && now.by !== me ? now : null;
}

/** Without a vote of their own, only the owner may see what others chose. */
export function withChange(item: Item, me: number, change: Change, owner: boolean): Item {
  const { choice } = change;
  const votes = choice ? { ...item.votes, [me]: choice } : owner ? Object.fromEntries(otherVotes(item, me)) : {};
  if (owner && item.rescued && choice === "reject" && !change.undo) item = { ...item, rescued: false };
  // An undo leaves a vote without a name, as on the Mac.
  item = { ...item, mine: choice && !change.undo ? (change.tag ?? "") : "" };
  if (item.decided === undefined) return { ...item, votes };
  const decided = decidedAfter(item.decided, me, change);
  const unsure = Object.values(votes).filter((c) => c === "maybe").length;
  return { ...item, votes, decided, stuck: !decided && choice === "maybe" && (item.stuck || unsure >= ENOUGH) };
}

export type Group = { id: number; items: Item[]; resolved: boolean };

/**
 * The owner settles a group for the trip. For anyone else it's settled once they've said yes or no to every shot.
 * In a split deck it's settled once every shot is decided, whoever did it.
 */
export function groupsOf(items: Item[], settled: Record<string, boolean>, me: number, owner: boolean): Group[] {
  const groups = new Map<number, Item[]>();
  for (const item of items) {
    if (item.group === null || item.error) continue;
    groups.set(item.group, [...(groups.get(item.group) ?? []), item]);
  }
  return [...groups]
    .filter(([, members]) => members.length > 1)
    .map(([id, members]) => {
      const choices = members.map((m) => decision(m, me));
      const sorted = !choices.some((c) => c === null || c === "maybe");
      // Sorting each on its own settles a set as well, unless the owner's album would get the same thing twice. Then it's worth another look.
      const twice = owner && members[0].decided === undefined && choices.filter(isKept).length > 1;
      return { id, items: members, resolved: (owner && members[0].decided === undefined && !!settled[id]) || (sorted && !twice) };
    });
}

/** Settling a set of similar shots takes one step instead of a swipe for each. */
export const swipesSaved = (groups: Group[], me: number) => groups.filter((g) => !g.resolved).reduce((sum, g) => sum + Math.max(0, g.items.filter((m) => decision(m, me) === null).length - 1), 0);

const sameValue = (a: unknown, b: unknown) => a === b || (typeof a === "object" && typeof b === "object" && JSON.stringify(a) === JSON.stringify(b));
// Both ways, because going back from a split deck takes details away.
const sameItem = (a: Item, b: Item) => (Object.keys({ ...a, ...b }) as (keyof Item)[]).every((key) => sameValue(a[key], b[key]));

/** A list asked for before a photo was turned can arrive after it, and must not turn it back. */
const newest = (old: Item, m: Item): Item => (old.v > m.v ? { ...m, v: old.v, w: old.w, h: old.h, o: old.o, face: old.face, faces: old.faces, soft: old.soft, guessed: old.guessed, unsure: old.unsure, frame: old.frame } : m);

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
    if (m.kind !== "photo" || m.error || !m.w || !m.h || decision(m, me) === "reject") return false;
    if (m.group === null) return true;
    if (seen.has(m.group)) return false;
    seen.add(m.group);
    return true;
  });
  const chosen: Item[] = [];
  for (const choice of ["share", "album", null, "maybe"] as const) {
    const pool = usable.filter((m) => decision(m, me) === choice);
    const take = Math.min(wanted - chosen.length, pool.length);
    for (let i = 0; i < take; i++) chosen.push(pool[Math.floor(((i + 0.5) * pool.length) / take)]);
  }
  return chosen.sort(byTime);
}

/** The photo that stands for some of the trip: a favorite, and one of the shape it's shown in if there is any, so little of it is cut off. */
export function coverOf(items: Item[], me: number, tall = false): Item | undefined {
  const best = highlights(items, me, 12);
  const liked = (m: Item) => ["share", "album"].indexOf(decision(m, me) ?? "") + 1 || 3;
  return best.sort((a, b) => liked(a) - liked(b) || Number(a.h > a.w !== tall) - Number(b.h > b.w !== tall))[0] ?? items[0];
}

/** An order where any first few come from all over, because a phone only has room for a few. */
export function spread<T>(all: T[]): T[] {
  // Half way first, then the quarters, then what's between those.
  const place = (i: number) => {
    let at = 0;
    for (let n = i, part = 0.5; n; n >>= 1, part /= 2) if (n & 1) at += part;
    return at;
  };
  return all.map((one, i) => ({ one, at: place(i) })).sort((a, b) => a.at - b.at).map(({ one }) => one);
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
    const vote = decision(item, me);
    const kept = isKept(vote);
    const now = kept || (vote === "reject" && managed.has(item.source)) ? vote : "";
    return now !== item.made[0] || (kept && (item.o !== item.made[1] || item.frame !== item.made[2] || (item.look?.key ?? "") !== item.made[3] || (item.shift || 0) !== (item.made[4] ?? 0)));
  });
}

/** Copies in Album that a look or an edit made different, as the folders were last made. Google Photos has those and not the originals. */
export const changedCopies = (items: Item[]) => items.filter((m) => isKept(m.made?.[0] || null) && m.made?.[3]).length;

export type FinishPlan = { album: number; feedAndStories: number; shareVideos: number; /** Copies that get a look. */ looks: number; /** Copies that are cropped or adjusted. */ edited: number; /** Copies that Photoshop has to make first. */ presets: number; inGoogle: number; rejectsMoved: number; rejectsLeft: number };

/** What's chosen for the album but was in Google Photos before, so it gets no copy. Like `copied` in `folders.py`. */
export function hadBefore(items: Item[], sources: Trip["sources"], me: number): Item[] {
  const theirs = new Set(sources.filter((s) => s.kind === "takeout" || s.kind === "google").map((s) => s.id));
  return items.filter((m) => !m.error && theirs.has(m.source) && m.frame === null && !m.look?.key && decision(m, me) === "album");
}

/** What the Mac does with what was decided when the trip is finished. */
export function finishPlan(items: Item[], sources: Trip["sources"], me: number): FinishPlan {
  const plan: FinishPlan = { album: 0, feedAndStories: 0, shareVideos: 0, looks: 0, edited: 0, presets: 0, inGoogle: 0, rejectsMoved: 0, rejectsLeft: 0 };
  const byId = new Map(sources.map((s) => [s.id, s]));
  const before = new Set(hadBefore(items, sources, me));
  for (const item of items) {
    const vote = decision(item, me);
    const source = byId.get(item.source);
    if (vote === "reject") plan[source?.managed ? "rejectsMoved" : "rejectsLeft"] += 1;
    if (item.error || !isKept(vote)) continue;
    if (before.has(item)) plan.inGoogle += 1;
    else plan.album += 1;
    // It names the look first, then the crop and what was adjusted.
    if (item.look?.key && !/^(trim|tone)/.test(item.look.key)) plan.looks += 1;
    if (item.look?.trim || item.look?.tone) plan.edited += 1;
    if (item.look?.key.includes(":adobe") && !(isKept(item.made?.[0] || null) && item.made?.[3] === item.look.key)) plan.presets += 1;
    if (vote === "share") plan[item.kind === "video" ? "shareVideos" : "feedAndStories"] += 1;
  }
  return plan;
}
