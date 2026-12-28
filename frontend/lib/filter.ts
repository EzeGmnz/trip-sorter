import type { Choice, Item, Source } from "./api";
import { shortDay } from "./format";
import { byOrder, CHOICES, dayOf, disagree, ORDERS, ownVote, type Order } from "./media";

export type Show = "todo" | Choice;
export const SHOWS: Show[] = ["todo", "album", "share", "maybe", "reject"];
export const showName = (show: Show) => (show === "todo" ? "To sort" : CHOICES[show].label);

export type Shape = "horizontal" | "vertical";
export const SHAPES: Record<Shape, string> = { horizontal: "Horizontal", vertical: "Vertical" };
export const SHAPE_ORDER = Object.keys(SHAPES) as Shape[];
const shapeOf = (item: Item): Shape => (item.h > item.w ? "vertical" : "horizontal");

type Flag = "blurry" | "unsure" | "similar" | "people" | "disagree" | "broken";
export const FLAGS: Record<Flag, string> = { blurry: "May be blurry", unsure: "Rotation to check", similar: "Similar shots", people: "With people", disagree: "We disagree", broken: "Couldn't be opened" };
export const FLAG_ORDER = Object.keys(FLAGS) as Flag[];

/** Options in one facet widen the result, and facets narrow each other. An empty facet lets everything through. */
export type Filter = { choice: Show[]; type: Item["kind"][]; shape: Shape[]; day: string[]; source: number[]; order: Order } & Record<Flag, boolean>;
export type Facet = Exclude<keyof Filter, "order">;

export const EVERYTHING: Filter = { choice: [], type: [], shape: [], day: [], source: [], order: "oldest", blurry: false, unsure: false, similar: false, people: false, disagree: false, broken: false };
export const TO_SORT: Filter = { ...EVERYTHING, choice: ["todo"] };

const known = <T extends string>(value: string | null, allowed: readonly T[]) => allowed.filter((a) => value?.split(",").includes(a));

/** Reads a filter from an address, ignoring anything it doesn't know. `usual` fills in when no choice is given. */
export function parseFilter(query: string, usual: Filter): Filter {
  const params = new URLSearchParams(query);
  const list = (name: string, valid: RegExp) => [...new Set(params.get(name)?.split(",").filter((v) => valid.test(v)))].sort();
  const choice = known(params.get("choice"), SHOWS);
  const type = known(params.get("type"), ["photo", "video"] as const);
  const shape = known(params.get("shape"), SHAPE_ORDER);
  const flag = (name: Flag) => params.get(name) === "1";
  return {
    choice: params.get("choice") === "all" || choice.length === SHOWS.length ? [] : choice.length ? choice : usual.choice,
    type: type.length === 2 ? [] : type,
    shape: shape.length === 2 ? [] : shape,
    day: list("day", /^\d{4}-\d\d-\d\d$/),
    source: list("source", /^\d+$/).map(Number),
    order: known(params.get("order"), Object.keys(ORDERS) as Order[])[0] ?? "oldest",
    blurry: flag("blurry"),
    unsure: flag("unsure"),
    similar: flag("similar"),
    people: flag("people"),
    disagree: flag("disagree"),
    broken: flag("broken"),
  };
}

/** Readable, and empty for the usual filter. */
export function filterQuery(filter: Filter, usual: Filter): string {
  const parts: string[] = [];
  if (filter.choice.join() !== usual.choice.join()) parts.push(`choice=${filter.choice.join(",") || "all"}`);
  if (filter.type.length) parts.push(`type=${filter.type.join(",")}`);
  if (filter.shape.length) parts.push(`shape=${filter.shape.join(",")}`);
  for (const flag of FLAG_ORDER) if (filter[flag]) parts.push(`${flag}=1`);
  if (filter.day.length) parts.push(`day=${filter.day.join(",")}`);
  if (filter.source.length) parts.push(`source=${filter.source.join(",")}`);
  if (filter.order !== "oldest") parts.push(`order=${filter.order}`);
  return parts.join("&");
}

export const isNarrowed = (filter: Filter) => filterQuery({ ...filter, order: "oldest" }, EVERYTHING) !== "";

export function toggle<T extends string | number>(list: T[], value: T): T[] {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
}

/** `held` are photos just turned. They stay among the ones to check, in case they need another turn. */
export type Viewer = { me: number; similar: Set<number>; held?: ReadonlySet<number> };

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
};

const passes: Record<Facet, (item: Item, filter: Filter, viewer: Viewer) => boolean> = {
  choice: (item, { choice }, { me }) => !choice.length || choice.includes(ownVote(item, me) ?? "todo"),
  type: (item, { type }) => !type.length || type.includes(item.kind),
  shape: (item, { shape }) => !shape.length || shape.includes(shapeOf(item)),
  day: (item, { day }) => !day.length || day.includes(dayOf(item)),
  source: (item, { source }) => !source.length || source.includes(item.source),
  blurry: (item, filter, viewer) => !filter.blurry || has.blurry(item, viewer),
  unsure: (item, filter, viewer) => !filter.unsure || has.unsure(item, viewer),
  similar: (item, filter, viewer) => !filter.similar || has.similar(item, viewer),
  people: (item, filter, viewer) => !filter.people || has.people(item, viewer),
  disagree: (item, filter, viewer) => !filter.disagree || has.disagree(item, viewer),
  broken: (item, filter, viewer) => !filter.broken || has.broken(item, viewer),
};
const FACETS = Object.keys(passes) as Facet[];

/** Files that couldn't be opened only show when nothing is filtered, or when they're asked for. */
export function applyFilter(items: Item[], filter: Filter, viewer: Viewer): Item[] {
  const active = FACETS.filter((f) => (Array.isArray(filter[f]) ? filter[f].length : filter[f]));
  const found = active.length ? items.filter((item) => (filter.broken || !item.error) && active.every((f) => passes[f](item, filter, viewer))) : items;
  return filter.order === "oldest" ? found : [...found].sort(byOrder[filter.order]);
}

export type FacetCounts = {
  total: number;
  choice: Map<Show, number>;
  type: Map<Item["kind"], number>;
  shape: Map<Shape, number>;
  day: Map<string, number>;
  source: Map<number, number>;
  flags: Record<Flag, number>;
};

/** How many photos each option would give, going by every facet except its own. */
export function facetCounts(items: Item[], filter: Filter, viewer: Viewer): FacetCounts {
  const counts: FacetCounts = { total: 0, choice: new Map(), type: new Map(), shape: new Map(), day: new Map(), source: new Map(), flags: { blurry: 0, unsure: 0, similar: 0, people: 0, disagree: 0, broken: 0 } };
  const add = <K,>(map: Map<K, number>, key: K, n: number) => map.set(key, (map.get(key) ?? 0) + n);
  for (const item of items) {
    const failed = FACETS.filter((f) => !passes[f](item, filter, viewer));
    const counted = (facet: Facet) => (failed.length === 0 || (failed.length === 1 && failed[0] === facet) ? 1 : 0);
    if (item.error) {
      counts.flags.broken += counted("broken");
      continue;
    }
    if (!failed.length) counts.total += 1;
    add(counts.choice, ownVote(item, viewer.me) ?? "todo", counted("choice"));
    add(counts.type, item.kind, counted("type"));
    add(counts.shape, shapeOf(item), counted("shape"));
    add(counts.day, dayOf(item), counted("day"));
    add(counts.source, item.source, counted("source"));
    for (const flag of FLAG_ORDER) if (has[flag](item, viewer)) counts.flags[flag] += counted(flag);
  }
  return counts;
}

export type Part = { label: string; without: (now: Filter) => Partial<Filter> };

/** Everything the filter narrows by, in plain words, each with the change that drops it. */
export function filterParts(filter: Filter, sources: Source[] = []): Part[] {
  const drop = <F extends "choice" | "type" | "shape" | "day" | "source">(facet: F, value: Filter[F][number]) => (now: Filter) => ({ [facet]: (now[facet] as unknown[]).filter((v) => v !== value) });
  return [
    ...filter.type.map((t) => ({ label: t === "video" ? "Videos" : "Photos", without: drop("type", t) })),
    ...filter.choice.map((c) => ({ label: showName(c), without: drop("choice", c) })),
    ...filter.shape.map((s) => ({ label: SHAPES[s], without: drop("shape", s) })),
    ...FLAG_ORDER.filter((f) => filter[f]).map((f) => ({ label: FLAGS[f], without: () => ({ [f]: false }) })),
    ...(filter.day.length > 2 ? [{ label: `${filter.day.length} days`, without: () => ({ day: [] }) }] : filter.day.map((d) => ({ label: shortDay(d), without: drop("day", d) }))),
    ...filter.source.map((id) => ({ label: sources.find((s) => s.id === id)?.label ?? "One source", without: drop("source", id) })),
  ];
}

/** The filter as one line, like "Videos, not sure, 5 May". Names of sources keep their capitals. */
export function describeFilter(filter: Filter, sources: Source[] = []): string {
  const parts = filterParts(filter, sources);
  const named = parts.length - filter.source.length;
  return parts.map(({ label }, i) => (i && i < named ? label.charAt(0).toLowerCase() + label.slice(1) : label)).join(", ");
}
