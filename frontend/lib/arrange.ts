"use client";

import { useCallback, useEffect } from "react";
import { useSession } from "@/components/App";
import { api, messageOf, type Item } from "./api";
import { useLoadWhenVisible, useStore } from "./hooks";
import type { Amounts, Reference } from "./match";
import type { Crop, Share, ShareAnswer, Story, Where } from "./share";
import { Store } from "./store";

const isShare = (answer?: ShareAnswer): answer is Share => !!answer && !("wait" in answer);

/** How Share is arranged. Each change shows at once, and they're saved one after another. */
class Arranger {
  private pending = 0;
  private line: Promise<unknown> = Promise.resolve();
  /** Goes up when one couldn't be saved. The ones after it were made on top of it, so they're let go as well. */
  private failed = 0;
  readonly store: Store<ShareAnswer>;

  constructor(private trip: number) {
    // An answer from before a change that's on its way would undo it on screen.
    this.store = new Store<ShareAnswer>(
      () => api<ShareAnswer>(`trips/${trip}/share`),
      (before, after) => (isShare(before) && isShare(after) && (this.pending > 0 || after.revision < before.revision) ? before : after),
    );
  }

  /** Resolves to whether it was saved, or to nothing if a later one still has to be. */
  change(show: (share: Share) => Share, body: () => object, tell: (problem: string) => void): Promise<boolean | undefined> {
    this.store.update((s) => (isShare(s) ? show(s) : s));
    const round = this.failed;
    this.pending += 1;
    const sent = this.line.then(async () => {
      try {
        if (round !== this.failed) return undefined;
        const seen = this.store.state().data;
        const answer = await api<Share>(`trips/${this.trip}/share`, { ...body(), seen: isShare(seen) ? seen.revision : 0 }, { timeout: 30000 });
        this.store.update((s) => (this.pending > 1 && isShare(s) ? { ...s, revision: answer.revision } : answer));
        return this.pending > 1 ? undefined : true;
      } catch (e) {
        this.failed += 1;
        tell(`That wasn't saved. ${messageOf(e)}`);
        return false;
      } finally {
        this.pending -= 1;
        if (round !== this.failed && !this.pending) void this.store.load();
      }
    });
    this.line = sent;
    return sent;
  }
}

const arrangers = new Map<number, Arranger>();
const arrangerOf = (trip: number) => {
  if (!arrangers.has(trip)) arrangers.set(trip, new Arranger(trip));
  return arrangers.get(trip)!;
};

/** `items` are what the crops depend on, so a photo that's turned or gets another choice asks again. `onSaved` runs once everything is. */
export function useShare(trip: number, items: Item[] | undefined, onSaved: () => void) {
  const { notify } = useSession();
  const arranger = arrangerOf(trip);
  const { store } = arranger;
  const { data, error } = useStore(store);
  useLoadWhenVisible(store.refresh);
  const known = items?.map((m) => `${m.id}:${m.v}:${m.decided?.choice ?? Object.values(m.votes).join("")}`).join();
  useEffect(() => {
    if (known !== undefined) void store.load();
  }, [known, store]);

  const change = useCallback(
    async (show: (share: Share) => Share, body: () => object) => {
      if (await arranger.change(show, body, notify)) onSaved();
    },
    [arranger, notify, onSaved],
  );
  /** Nothing goes back to the automatic crop. */
  const crop = (item: Item, where: Where, made: Crop | null) =>
    change(
      (share) => {
        const crops = { ...share.crops[where] };
        if (made) crops[item.id] = made;
        else delete crops[item.id];
        return { ...share, crops: { ...share.crops, [where]: crops } };
      },
      () => ({ action: "crop", id: item.id, where, crop: made && ("whole" in made ? made : { ...made, o: item.o }) }),
    );
  const order = (next: { posts?: number[][]; stories?: Story[] }) =>
    change(
      (share) => ({ ...share, ...next }),
      () => ({ action: "order", ...next }),
    );
  /** Everything as it was taken again, each on its own. The crops stay. */
  const reset = (where: Where) =>
    change(
      (share) => share,
      () => ({ action: "order", [where === "feed" ? "posts" : "stories"]: null }),
    );
  /** What goes in the feed or the stories. Nothing is everything that's Share, also what joins later. */
  const pick = (where: Where, ids: number[] | null) =>
    change(
      (share) => share,
      () => ({ action: "pick", where, ids }),
    );
  /** Matches a place to a picture, or to nothing. Photos that stay as they are keep doing that. */
  const match = (where: Where, how: (Reference & Amounts) | null) =>
    change(
      (share) => ({ ...share, match: { ...share.match, [where]: how && { ...how, out: share.match[where]?.out ?? [] } } }),
      () => ({ action: "match", where, match: how && { ref: how.ref, strength: how.strength, glow: how.glow, grain: how.grain } }),
    );
  /** Leaves one photo as it is there, or matches it again. */
  const leave = (id: number, where: Where, out: boolean) =>
    change(
      (share) => {
        const now = share.match[where];
        return now ? { ...share, match: { ...share.match, [where]: { ...now, out: [...now.out.filter((i) => i !== id), ...(out ? [id] : [])] } } } : share;
      },
      () => ({ action: "leave", id, where, out }),
    );
  return { share: isShare(data) ? data : undefined, wait: !!data && "wait" in data, error, reload: store.load, crop, order, reset, pick, match, leave };
}
