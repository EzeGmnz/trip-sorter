import type { Choice, Item } from "./api";

export type Outcome = "first" | "second" | "both" | "neither";

/** Similar shots meet each other first, and the rest meet their neighbors in time. An odd one out ends up alone. */
export function makePairs(items: Pick<Item, "id" | "group">[]): number[][] {
  const place = new Map(items.map((m, i) => [m.id, i]));
  const waiting = new Map<number, number>();
  const pairs: number[][] = [];
  for (const { id, group } of items) {
    if (group === null) continue;
    const other = waiting.get(group);
    if (other === undefined) waiting.set(group, id);
    else {
      pairs.push([other, id]);
      waiting.delete(group);
    }
  }
  const paired = new Set(pairs.flat());
  const rest = items.filter((m) => !paired.has(m.id)).map((m) => m.id);
  for (let i = 0; i < rest.length; i += 2) pairs.push(rest.slice(i, i + 2));
  return pairs.sort((a, b) => a.length < b.length ? 1 : a.length > b.length ? -1 : place.get(a[0])! - place.get(b[0])!);
}

export function settle(pair: number[], outcome: Outcome): { id: number; choice: Choice }[] {
  return pair.map((id, i) => ({
    id,
    choice: outcome === "both" || outcome === (i === 0 ? "first" : "second") ? "album" : "reject",
  }));
}
