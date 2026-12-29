import type { Trip } from "./api";
import { count, number } from "./format";
import type { Counts } from "./media";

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
  return [
    sets > 0 && { href: "duplicates", label: "Choose between similar shots", left: count(sets, "set") },
    unsure > 0 && { href: "compare", label: "Compare the not sure ones", left: number(unsure) },
    owner && trip && !finished && { href: "finish", label: "Finish the trip", left: `${number(counts.album + counts.share)} to keep` },
    owner && finished && old && { href: "finish", label: "Update the folders", ...(changed > 0 && { left: `${number(changed)} changed` }) },
    owner && finished && !old && !trip.album_verified && { href: "finish", label: "Upload to Google Photos" },
    { href: "sort?choice=all", label: "Look through your choices", left: number(total) },
  ].filter((s) => !!s);
}
