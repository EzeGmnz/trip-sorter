import { type Choice, type Item, type Trip } from "./api";

export const CHOICES: Record<Choice, { label: string; hint: string }> = {
  reject: { label: "No", hint: "left" },
  maybe: { label: "Not sure", hint: "down" },
  share: { label: "Share", hint: "up" },
  album: { label: "Album", hint: "right" },
};
export const CHOICE_ORDER: Choice[] = ["reject", "maybe", "share", "album"];

export type Filter = "todo" | "all" | "soft" | "video" | "maybe" | "disagree";
export const FILTERS: Record<Filter, string> = {
  todo: "To sort",
  all: "All",
  soft: "Blurry",
  video: "Videos",
  maybe: "Not sure",
  disagree: "We disagree",
};

export const byTime = (a: Item, b: Item) => (a.taken ?? "").localeCompare(b.taken ?? "") || a.file.localeCompare(b.file) || a.id - b.id;

export const ownVote = (item: Item, me: number): Choice | null => item.votes[me] ?? null;

export const otherVotes = (item: Item, me: number) => Object.entries(item.votes).filter(([person]) => Number(person) !== me);

export function disagree(item: Item, me: number) {
  const mine = ownVote(item, me);
  return mine !== null && otherVotes(item, me).some(([, choice]) => choice !== mine);
}

export function matches(item: Item, filter: Filter, me: number) {
  if (item.error) return false;
  switch (filter) {
    case "todo":
      return ownVote(item, me) === null;
    case "all":
      return true;
    case "soft":
      return item.soft;
    case "video":
      return item.kind === "video";
    case "maybe":
      return ownVote(item, me) === "maybe";
    case "disagree":
      return disagree(item, me);
  }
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

export function sharpest(items: Item[]): number | null {
  const rated = items.filter((i) => i.sharp !== null).sort((a, b) => b.sharp! - a.sharp!);
  return rated.length > 1 && rated[0].sharp! > rated[1].sharp! ? rated[0].id : null;
}

export function byDay(items: Item[]): { day: string; items: Item[] }[] {
  const days: { day: string; items: Item[] }[] = [];
  for (const item of items) {
    const day = item.error || !item.taken ? "" : item.taken.slice(0, 10);
    const last = days.at(-1);
    if (last?.day === day) last.items.push(item);
    else days.push({ day, items: [item] });
  }
  return days;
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
    if (vote === "album" && (source?.kind === "takeout" || source?.kind === "google")) plan.inGoogle += 1;
    else plan.album += 1;
    if (vote === "share") plan[item.kind === "video" ? "shareVideos" : "feedAndStories"] += 1;
  }
  return plan;
}
