import type { Choice, Item, Named, Source } from "./api";
import { shortDay } from "./format";
import { isNamed, tidy } from "./search";
import { byOrder, byTime, CHOICES, dayOf, decision, disagree, isKept, ORDERS, otherVotes, ownVote, type Order } from "./media";

export type Show = "todo" | Choice;
export const SHOWS: Show[] = ["todo", "album", "share", "maybe", "reject"];
export const showName = (show: Show) => (show === "todo" ? "To sort" : CHOICES[show].label);

export type Shape = "horizontal" | "vertical";
export const SHAPES: Record<Shape, string> = { horizontal: "Horizontal", vertical: "Vertical" };
export const SHAPE_ORDER = Object.keys(SHAPES) as Shape[];
const shapeOf = (item: Item): Shape => (item.h > item.w ? "vertical" : "horizontal");

/** Lists for looking at each other's choices. */
export type ReviewFlag = "theypicked" | "ipicked" | "notsure" | "disagree" | "theirno" | "picks";
type Flag = "blurry" | "unsure" | "similar" | "people" | "broken" | ReviewFlag;
export const FLAGS: Record<Flag, string> = {
  blurry: "May be blurry",
  unsure: "Rotation to check",
  similar: "Similar shots",
  people: "With people",
  broken: "Couldn't be opened",
  theypicked: "They picked, I didn't",
  ipicked: "I picked, they didn't",
  notsure: "Someone wasn't sure",
  disagree: "We disagree",
  theirno: "Rejected by the other person",
  picks: "Everyone's picks",
};
export const FLAG_ORDER = Object.keys(FLAGS) as Flag[];
const REVIEWS: Record<"everyone" | "split", ReviewFlag[]> = { everyone: ["theypicked", "ipicked", "notsure", "disagree", "picks"], split: ["theirno", "notsure", "picks"] };
export const reviewFlags = (split: boolean) => REVIEWS[split ? "split" : "everyone"];
export const PLAIN_FLAGS = FLAG_ORDER.filter(
  (f) =>
    !Object.values(REVIEWS)
      .flat()
      .includes(f as ReviewFlag),
);
const NO_FLAGS = Object.fromEntries(FLAG_ORDER.map((f) => [f, false])) as Record<Flag, boolean>;

/** Options in one facet widen the result, and facets narrow each other. An empty facet lets everything through. */
export type Filter = { choice: Show[]; type: Item["kind"][]; shape: Shape[]; day: string[]; source: number[]; /** People found in the photos. */ who: number[]; /** Parts of the trip. NO_PART is everything outside them. */ part: number[]; /** What the owner put together. */ set: number[]; /** Words that say what's in a photo. */ find: string; /** How many times to show more of what was found. */ more: number; order: Order } & Record<Flag, boolean>;
export type Facet = Exclude<keyof Filter, "order" | "more">;

export const NO_PART = 0;
export const NO_PART_NAME = "Not in a part";
export const EVERYTHING: Filter = { choice: [], type: [], shape: [], day: [], source: [], who: [], part: [], set: [], find: "", more: 0, order: "oldest", ...NO_FLAGS };
export const TO_SORT: Filter = { ...EVERYTHING, choice: ["todo"] };

const known = <T extends string>(value: string | null, allowed: readonly T[]) => allowed.filter((a) => value?.split(",").includes(a));

/** Reads a filter from an address, ignoring anything it doesn't know. `usual` fills in when no choice is given. */
export function parseFilter(query: string, usual: Filter): Filter {
  const params = new URLSearchParams(query);
  const list = (name: string, valid: RegExp) =>
    [
      ...new Set(
        params
          .get(name)
          ?.split(",")
          .filter((v) => valid.test(v)),
      ),
    ].sort();
  const choice = known(params.get("choice"), SHOWS);
  const type = known(params.get("type"), ["photo", "video"] as const);
  const shape = known(params.get("shape"), SHAPE_ORDER);
  const find = tidy(params.get("find") ?? "");
  return {
    choice: params.get("choice") === "all" || choice.length === SHOWS.length ? [] : choice.length ? choice : usual.choice,
    type: type.length === 2 ? [] : type,
    shape: shape.length === 2 ? [] : shape,
    day: list("day", /^\d{4}-\d\d-\d\d$/),
    source: list("source", /^\d+$/).map(Number),
    who: list("who", /^\d+$/).map(Number),
    part: list("part", /^\d+$/).map(Number),
    set: list("set", /^\d+$/).map(Number),
    find,
    more: find ? Math.min(999, Number(/^\d+$/.exec(params.get("more") ?? "")?.[0] ?? 0)) : 0,
    order: known(params.get("order"), ordersOf(find))[0] ?? usualOrder(find),
    ...(Object.fromEntries(FLAG_ORDER.map((f) => [f, params.get(f) === "1"])) as Record<Flag, boolean>),
  };
}

/** What was found is best looked at best first. Without a search there is no best. */
export const usualOrder = (find: string): Order => (find ? "best" : "oldest");
export const ordersOf = (find: string) => (Object.keys(ORDERS) as Order[]).filter((order) => find || order !== "best");

/** Readable, and empty for the usual filter. */
export function filterQuery(filter: Filter, usual: Filter): string {
  const parts: string[] = [];
  if (filter.choice.join() !== usual.choice.join()) parts.push(`choice=${filter.choice.join(",") || "all"}`);
  if (filter.type.length) parts.push(`type=${filter.type.join(",")}`);
  if (filter.shape.length) parts.push(`shape=${filter.shape.join(",")}`);
  for (const flag of FLAG_ORDER) if (filter[flag]) parts.push(`${flag}=1`);
  if (filter.day.length) parts.push(`day=${filter.day.join(",")}`);
  if (filter.source.length) parts.push(`source=${filter.source.join(",")}`);
  if (filter.who.length) parts.push(`who=${filter.who.join(",")}`);
  if (filter.part.length) parts.push(`part=${filter.part.join(",")}`);
  if (filter.set.length) parts.push(`set=${filter.set.join(",")}`);
  if (filter.find) parts.push(`find=${filter.find.replaceAll(" ", "+")}`);
  if (filter.find && filter.more) parts.push(`more=${filter.more}`);
  if (filter.order !== usualOrder(filter.find) && (filter.find || filter.order !== "best")) parts.push(`order=${filter.order}`);
  return parts.join("&");
}

export const isNarrowed = (filter: Filter) => filterQuery({ ...filter, order: usualOrder(filter.find) }, EVERYTHING) !== "";

export function toggle<T extends string | number>(list: T[], value: T): T[] {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
}

/** What the Mac found for some words: the place of each photo, best first, and how many of them probably match. It's never certain. */
export type Matches = { words: string; places: ReadonlyMap<number, number>; likely: number };
/** How many more of what was found each "Show more" gives. */
export const MORE = 40;
/** `held` are photos just turned. They stay among the ones to check, in case they need another turn. */
export type Viewer = { me: number; similar: Set<number>; held?: ReadonlySet<number>; found?: Matches };

/** Where a photo comes among what was found. One whose file has that name comes first. */
const placeOf = (item: Item, words: string, found?: Matches) => (isNamed(item, words) ? -1 : ((found?.words === words ? found.places.get(item.id) : undefined) ?? Infinity));
/** Whether there's more to show, further down. */
export const hasMore = ({ find, more }: Filter, found?: Matches) => !!find && found?.words === find && found.likely + more * MORE < found.places.size;

/** Puts photos in the order that's asked for. */
export function orderOf({ order, find }: Filter, found?: Matches): (a: Item, b: Item) => number {
  if (order !== "best") return byOrder[order];
  const place = (item: Item) => placeOf(item, find, found);
  // Without the places yet, or for photos that just arrived, there's nothing to subtract.
  return (a, b) => (place(a) === place(b) ? byTime(a, b) : place(a) - place(b));
}

/** Groups with at least two shots that can be shown. */
export function similarGroups(items: Item[]): Set<number> {
  const seen = new Set<number>();
  const several = new Set<number>();
  for (const { group, error } of items) {
    if (group === null || error) continue;
    if (seen.has(group)) several.add(group);
    seen.add(group);
  }
  return several;
}

const has: Record<Flag, (item: Item, viewer: Viewer) => boolean> = {
  blurry: (item) => item.soft,
  unsure: (item, { held }) => item.unsure || !!held?.has(item.id),
  similar: (item, { similar }) => item.group !== null && similar.has(item.group),
  people: (item) => item.faces > 0,
  disagree: (item, { me }) => disagree(item, me),
  broken: (item) => !!item.error,
  theypicked: (item, { me }) => isPassed(ownVote(item, me)) && (!!item.rescued || otherVotes(item, me).some(([, c]) => isKept(c))),
  ipicked: (item, { me }) => isKept(ownVote(item, me)) && otherVotes(item, me).some(([, c]) => isPassed(c)),
  // In a split deck a decision ends the doubt.
  notsure: (item) => !item.decided && (!!item.stuck || Object.values(item.votes).includes("maybe")),
  // Saying no as well is what takes it off this list.
  theirno: (item, { me }) => item.decided?.choice === "reject" && (!!item.rescued || (item.decided.by !== me && ownVote(item, me) !== "reject")),
  picks: (item) => isKept(item.decided?.choice) || Object.values(item.votes).some(isKept),
};
const isPassed = (choice: Choice | null) => choice === "reject" || choice === "maybe";
export const inReview = (flag: ReviewFlag, item: Item, me: number) => !item.error && has[flag](item, { me, similar: NO_GROUPS });
const NO_GROUPS = new Set<number>();

const passes: Record<Facet, (item: Item, filter: Filter, viewer: Viewer) => boolean> = {
  choice: (item, { choice }, { me }) => !choice.length || choice.includes(decision(item, me) ?? "todo"),
  type: (item, { type }) => !type.length || type.includes(item.kind),
  shape: (item, { shape }) => !shape.length || shape.includes(shapeOf(item)),
  day: (item, { day }) => !day.length || day.includes(dayOf(item)),
  source: (item, { source }) => !source.length || source.includes(item.source),
  part: (item, { part }) => !part.length || part.includes(item.part ?? NO_PART),
  set: (item, { set }) => !set.length || set.some((id) => item.in.includes(id)),
  find: (item, { find, more }, { found }) => !find || placeOf(item, find, found) < (found?.likely ?? 0) + more * MORE,
  who: (item, { who }) => !who.length || who.some((id) => item.who.includes(id)),
  ...(Object.fromEntries(FLAG_ORDER.map((f) => [f, (item: Item, filter: Filter, viewer: Viewer) => !filter[f] || has[f](item, viewer)])) as Record<Flag, (item: Item, filter: Filter, viewer: Viewer) => boolean>),
};
const FACETS = Object.keys(passes) as Facet[];

/** Files that couldn't be opened only show when nothing is filtered, or when they're asked for. */
export function applyFilter(items: Item[], filter: Filter, viewer: Viewer): Item[] {
  const active = FACETS.filter((f) => (Array.isArray(filter[f]) ? (filter[f] as unknown[]).length : filter[f]));
  const found = active.length ? items.filter((item) => (filter.broken || !item.error) && active.every((f) => passes[f](item, filter, viewer))) : items;
  return filter.order === "oldest" ? found : [...found].sort(orderOf(filter, viewer.found));
}

export type FacetCounts = {
  total: number;
  choice: Map<Show, number>;
  type: Map<Item["kind"], number>;
  shape: Map<Shape, number>;
  day: Map<string, number>;
  source: Map<number, number>;
  who: Map<number, number>;
  part: Map<number, number>;
  set: Map<number, number>;
  flags: Record<Flag, number>;
};

/** How many photos each option would give, going by every facet except its own. */
export function facetCounts(items: Item[], filter: Filter, viewer: Viewer): FacetCounts {
  const counts: FacetCounts = { total: 0, choice: new Map(), type: new Map(), shape: new Map(), day: new Map(), source: new Map(), who: new Map(), part: new Map(), set: new Map(), flags: Object.fromEntries(FLAG_ORDER.map((f) => [f, 0])) as Record<Flag, number> };
  const add = <K>(map: Map<K, number>, key: K, n: number) => map.set(key, (map.get(key) ?? 0) + n);
  for (const item of items) {
    const failed = FACETS.filter((f) => !passes[f](item, filter, viewer));
    const counted = (facet: Facet) => (failed.length === 0 || (failed.length === 1 && failed[0] === facet) ? 1 : 0);
    if (item.error) {
      counts.flags.broken += counted("broken");
      continue;
    }
    if (!failed.length) counts.total += 1;
    add(counts.choice, decision(item, viewer.me) ?? "todo", counted("choice"));
    add(counts.type, item.kind, counted("type"));
    add(counts.shape, shapeOf(item), counted("shape"));
    add(counts.day, dayOf(item), counted("day"));
    add(counts.source, item.source, counted("source"));
    add(counts.part, item.part ?? NO_PART, counted("part"));
    for (const id of item.in) add(counts.set, id, counted("set"));
    for (const id of item.who) add(counts.who, id, counted("who"));
    for (const flag of FLAG_ORDER) if (has[flag](item, viewer)) counts.flags[flag] += counted(flag);
  }
  return counts;
}

export type Part = { label: string; without: (now: Filter) => Partial<Filter> };

/** Everything the filter narrows by, in plain words, each with the change that drops it. */
export function filterParts(filter: Filter, sources: Source[] = [], people: Named[] = [], parts: Named[] = [], sets: Named[] = []): Part[] {
  const drop =
    <F extends "choice" | "type" | "shape" | "day" | "source" | "who" | "part" | "set">(facet: F, value: Filter[F][number]) =>
    (now: Filter) => ({ [facet]: (now[facet] as unknown[]).filter((v) => v !== value) });
  return [
    ...filter.type.map((t) => ({ label: t === "video" ? "Videos" : "Photos", without: drop("type", t) })),
    ...filter.choice.map((c) => ({ label: showName(c), without: drop("choice", c) })),
    ...filter.shape.map((s) => ({ label: SHAPES[s], without: drop("shape", s) })),
    ...FLAG_ORDER.filter((f) => filter[f]).map((f) => ({ label: FLAGS[f], without: () => ({ [f]: false }) })),
    ...(filter.day.length > 2 ? [{ label: `${filter.day.length} days`, without: () => ({ day: [] }) }] : filter.day.map((d) => ({ label: shortDay(d), without: drop("day", d) }))),
    ...filter.source.map((id) => ({ label: sources.find((s) => s.id === id)?.label ?? "One source", without: drop("source", id) })),
    ...filter.who.map((id) => ({ label: people.find((p) => p.id === id)?.name ?? "One person", without: drop("who", id) })),
    ...filter.part.map((id) => ({ label: id === NO_PART ? NO_PART_NAME : (parts.find((p) => p.id === id)?.name ?? "One part"), without: drop("part", id) })),
    ...filter.set.map((id) => ({ label: sets.find((s) => s.id === id)?.name ?? "One collection", without: drop("set", id) })),
    ...(filter.find ? [{ label: `“${filter.find}”`, without: () => NOT_SEARCHED }] : []),
  ];
}

/** Without the words, the photos go back in the order they were taken. */
const NOT_SEARCHED = { find: "", more: 0, order: "oldest" } satisfies Partial<Filter>;

/** The filter as one line, like "Videos, not sure, 5 May". Names of sources, people, parts and collections keep their capitals. */
export function describeFilter(filter: Filter, sources: Source[] = [], people: Named[] = [], parts: Named[] = [], sets: Named[] = []): string {
  const all = filterParts(filter, sources, people, parts, sets);
  const named = all.length - filter.source.length - filter.who.length - filter.part.length - filter.set.length - Number(!!filter.find);
  return all.map(({ label }, i) => (i && i < named ? label.charAt(0).toLowerCase() + label.slice(1) : label)).join(", ");
}
