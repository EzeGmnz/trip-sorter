import type { Choice, Item, Source } from "./api";
import { shortDay } from "./format";
import { CHOICES, dayOf, disagree, ownVote } from "./media";

export type Show = "todo" | Choice;
export const SHOWS: Show[] = ["todo", "album", "share", "maybe", "reject"];
export const showName = (show: Show) => (show === "todo" ? "To sort" : CHOICES[show].label);

type Flag = "blurry" | "similar" | "people" | "disagree";
export const FLAGS: Record<Flag, string> = { blurry: "May be blurry", similar: "Similar shots", people: "With people", disagree: "We disagree" };
export const FLAG_ORDER = Object.keys(FLAGS) as Flag[];

/** Options in one facet widen the result, and facets narrow each other. An empty facet lets everything through. */
export type Filter = { choice: Show[]; type: Item["kind"][]; day: string[]; source: number[]; newest: boolean } & Record<Flag, boolean>;
export type Facet = Exclude<keyof Filter, "newest">;

export const EVERYTHING: Filter = { choice: [], type: [], day: [], source: [], newest: false, blurry: false, similar: false, people: false, disagree: false };
export const TO_SORT: Filter = { ...EVERYTHING, choice: ["todo"] };

const known = <T extends string>(value: string | null, allowed: readonly T[]) => allowed.filter((a) => value?.split(",").includes(a));

/** Reads a filter from an address, ignoring anything it doesn't know. `usual` fills in when no choice is given. */
export function parseFilter(query: string, usual: Filter): Filter {
  const params = new URLSearchParams(query);
  const list = (name: string, valid: RegExp) => [...new Set(params.get(name)?.split(",").filter((v) => valid.test(v)))].sort();
  const choice = known(params.get("choice"), SHOWS);
  const type = known(params.get("type"), ["photo", "video"] as const);
  const flag = (name: Flag) => params.get(name) === "1";
  return {
    choice: params.get("choice") === "all" || choice.length === SHOWS.length ? [] : choice.length ? choice : usual.choice,
    type: type.length === 2 ? [] : type,
    day: list("day", /^\d{4}-\d\d-\d\d$/),
    source: list("source", /^\d+$/).map(Number),
    newest: params.get("order") === "newest",
    blurry: flag("blurry"),
    similar: flag("similar"),
    people: flag("people"),
    disagree: flag("disagree"),
  };
}

/** Readable, and empty for the usual filter. */
export function filterQuery(filter: Filter, usual: Filter): string {
  const parts: string[] = [];
  if (filter.choice.join() !== usual.choice.join()) parts.push(`choice=${filter.choice.join(",") || "all"}`);
  if (filter.type.length) parts.push(`type=${filter.type.join(",")}`);
  for (const flag of FLAG_ORDER) if (filter[flag]) parts.push(`${flag}=1`);
  if (filter.day.length) parts.push(`day=${filter.day.join(",")}`);
  if (filter.source.length) parts.push(`source=${filter.source.join(",")}`);
  if (filter.newest) parts.push("order=newest");
  return parts.join("&");
}

export const isNarrowed = (filter: Filter) => filterQuery({ ...filter, newest: false }, EVERYTHING) !== "";

export function toggle<T extends string | number>(list: T[], value: T): T[] {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
}

export type Viewer = { me: number; similar: Set<number> };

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
  similar: (item, { similar }) => item.group !== null && similar.has(item.group),
  people: (item) => item.faces > 0,
  disagree: (item, { me }) => disagree(item, me),
};

const passes: Record<Facet, (item: Item, filter: Filter, viewer: Viewer) => boolean> = {
  choice: (item, { choice }, { me }) => !choice.length || choice.includes(ownVote(item, me) ?? "todo"),
  type: (item, { type }) => !type.length || type.includes(item.kind),
  day: (item, { day }) => !day.length || day.includes(dayOf(item)),
  source: (item, { source }) => !source.length || source.includes(item.source),
  blurry: (item, filter, viewer) => !filter.blurry || has.blurry(item, viewer),
  similar: (item, filter, viewer) => !filter.similar || has.similar(item, viewer),
  people: (item, filter, viewer) => !filter.people || has.people(item, viewer),
  disagree: (item, filter, viewer) => !filter.disagree || has.disagree(item, viewer),
};
const FACETS = Object.keys(passes) as Facet[];

/** Files that couldn't be opened only show when nothing is filtered. */
export function applyFilter(items: Item[], filter: Filter, viewer: Viewer): Item[] {
  const active = FACETS.filter((f) => (Array.isArray(filter[f]) ? filter[f].length : filter[f]));
  const found = active.length ? items.filter((item) => !item.error && active.every((f) => passes[f](item, filter, viewer))) : items;
  return filter.newest ? [...found].reverse() : found;
}

export type FacetCounts = {
  total: number;
  choice: Map<Show, number>;
  type: Map<Item["kind"], number>;
  day: Map<string, number>;
  source: Map<number, number>;
  flags: Record<Flag, number>;
};

/** How many photos each option would give, going by every facet except its own. */
export function facetCounts(items: Item[], filter: Filter, viewer: Viewer): FacetCounts {
  const counts: FacetCounts = { total: 0, choice: new Map(), type: new Map(), day: new Map(), source: new Map(), flags: { blurry: 0, similar: 0, people: 0, disagree: 0 } };
  const add = <K,>(map: Map<K, number>, key: K, n: number) => map.set(key, (map.get(key) ?? 0) + n);
  for (const item of items) {
    if (item.error) continue;
    const failed = FACETS.filter((f) => !passes[f](item, filter, viewer));
    const counted = (facet: Facet) => (failed.length === 0 || (failed.length === 1 && failed[0] === facet) ? 1 : 0);
    if (!failed.length) counts.total += 1;
    add(counts.choice, ownVote(item, viewer.me) ?? "todo", counted("choice"));
    add(counts.type, item.kind, counted("type"));
    add(counts.day, dayOf(item), counted("day"));
    add(counts.source, item.source, counted("source"));
    for (const flag of FLAG_ORDER) if (has[flag](item, viewer)) counts.flags[flag] += counted(flag);
  }
  return counts;
}

/** The filter in plain words, like "Videos, not sure, 5 May". */
export function describeFilter(filter: Filter, sources: Source[] = []): string {
  const words = [
    ...filter.type.map((t) => (t === "video" ? "Videos" : "Photos")),
    ...filter.choice.map(showName),
    ...FLAG_ORDER.filter((f) => filter[f]).map((f) => FLAGS[f]),
    ...(filter.day.length > 2 ? [`${filter.day.length} days`] : filter.day.map((day) => shortDay(day))),
  ].map((word, i) => (i ? word.charAt(0).toLowerCase() + word.slice(1) : word));
  return [...words, ...filter.source.map((id) => sources.find((s) => s.id === id)?.label ?? "One source")].join(", ");
}
