import type { Choice } from "./api";

export type Outcome = "first" | "second" | "both" | "neither";

/** Two at a time in time order, so neighboring shots meet each other. An odd one out ends up alone. */
export function makePairs(ids: number[]): number[][] {
  const pairs: number[][] = [];
  for (let i = 0; i < ids.length; i += 2) pairs.push(ids.slice(i, i + 2));
  return pairs;
}

export function settle(pair: number[], outcome: Outcome): { id: number; choice: Choice }[] {
  return pair.map((id, i) => ({
    id,
    choice: outcome === "both" || outcome === (i === 0 ? "first" : "second") ? "album" : "reject",
  }));
}
