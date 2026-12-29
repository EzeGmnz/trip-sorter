import type { Item, Trip } from "./api";
import { count, number } from "./format";
import { changedSince, countChoices, groupsOf, type Counts } from "./media";

export type Step = { href: string; label: string; /** How much of it there is. */ left?: string };
type State = {
  counts: Counts;
  /** Sets of similar shots nobody chose from yet. */ sets: number;
  /** Photos that wait for someone to be sure. */ unsure: number;
  /** Photos that changed since the folders were made. */ changed: number;
  owner: boolean;
  trip?: Pick<Trip, "finished" | "album_verified" | "share_changed">;
};

/** What's still to do with a trip, the next thing first. It never ends in a dead end: the last one is only to look. */
export function nextSteps({ counts, sets, unsure, changed, owner, trip }: State): Step[] {
  const { todo, total } = counts;
  if (todo) return [{ href: "sort", label: todo === total ? "Start sorting" : "Keep sorting", left: `${number(todo)} left` }];
  const finished = trip?.finished;
  const old = changed > 0 || !!trip?.share_changed;
  const folders = [
    owner && trip && !finished && { href: "finish", label: "Finish the trip", left: `${number(counts.album + counts.share)} to keep` },
    owner && finished && old && { href: "finish", label: "Update the folders", ...(changed > 0 && { left: `${number(changed)} changed` }) },
    owner && finished && !old && !trip.album_verified && { href: "finish", label: "Upload to Google Photos" },
  ];
  const choosing = [
    sets > 0 && { href: "duplicates", label: "Choose between similar shots", left: count(sets, "set") },
    unsure > 0 && { href: "compare", label: "Compare the not sure ones", left: number(unsure) },
  ];
  // Finishing with some still open was on purpose, so they don't come before the upload anymore.
  return [...(owner && finished ? [...folders, ...choosing] : [...choosing, ...folders]), { href: "sort?choice=all", label: "Look through your choices", left: number(total) }].filter((s) => !!s);
}

type Known = { items: Item[]; groups: Record<string, boolean>; me: number; owner: boolean; split: boolean; trip?: Trip };

/** What `nextSteps` has to know, from what a page of a trip has. */
export function stateOf({ items, groups, me, owner, split, trip }: Known): State {
  const readable = items.filter((m) => !m.error);
  const counts = countChoices(items, me);
  return {
    counts,
    sets: groupsOf(items, groups, me, owner).filter((g) => !g.resolved).length,
    unsure: split ? (owner ? readable.filter((m) => m.stuck).length : 0) : counts.maybe,
    changed: owner && trip ? changedSince(readable, trip.sources, me).length : 0,
    owner,
    trip,
  };
}
