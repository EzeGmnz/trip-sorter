import { api, type Changes, type Item, type MediaList } from "./api";
import { byTime, reuseItems, withChange } from "./media";
import { Store } from "./store";
import type { Session } from "@/components/App";

/** Often enough to feel live. Each ask is a few bytes, unlike the list of a whole trip. */
export const EVERY = 2000;
/** Nobody should wait long to start, even when the Mac is slow to say what others are on. */
const FIRST_WAIT = 2000;

/** Set while a finger moves a photo. */
export const finger = { down: false };

const mergeLists = (before: MediaList, after: MediaList): MediaList => {
  const media = reuseItems(before.media, after.media);
  const groups = JSON.stringify(before.groups) === JSON.stringify(after.groups) ? before.groups : after.groups;
  return media === before.media && groups === before.groups && before.mode === after.mode ? { ...before, revision: after.revision } : { ...after, media, groups };
};

/** A trip's photos, kept up to date by asking only what changed. */
export class LiveList extends Store<MediaList> {
  /** Photos others are on in a split deck, or nothing before the Mac first said. */
  others?: ReadonlySet<number>;
  private asking: Promise<void> | null = null;

  constructor(
    private trip: number,
    private session: Session,
  ) {
    super(async () => {
      const since = Date.now();
      const list = await api<MediaList>(`trips/${trip}/media`);
      return { ...list, media: this.withWaiting(list.media, since).sort(byTime) };
    }, mergeLists);
  }

  /** Choices that were made here but that the Mac's answer may not have yet. */
  private withWaiting(media: Item[], since: number) {
    const { me, owner, queue } = this.session;
    const newer = queue.newerThan(since);
    return newer.size ? media.map((item) => (newer.has(item.id) ? withChange(item, me.id, newer.get(item.id)!, owner) : item)) : media;
  }

  /** Gets what changed until now, even if an earlier ask is still on its way. */
  catchUp = async (hold?: number[]): Promise<void> => {
    await this.asking;
    return this.ask(hold);
  };

  /** Asks unless that's already happening. */
  ask = (hold?: number[]): Promise<void> => {
    const first = async () => {
      await this.refresh();
      // Before anything is dealt, someone splitting the deck has to know what others are on.
      if (this.state().data?.mode === "split") await this.changes(hold);
    };
    return (this.asking ??= (this.state().data ? this.changes(hold) : first()).finally(() => {
      this.asking = null;
    }));
  };

  private async changes(hold?: number[]) {
    const since = Date.now();
    let changes: Changes;
    try {
      changes = await api<Changes>(`trips/${this.trip}/changes?since=${this.state().data!.revision}${hold ? `&hold=${hold.join()}` : ""}`, undefined, { timeout: this.others ? 10000 : FIRST_WAIT });
    } catch {
      // The next ask is moments away, and choices waiting to be saved already say when the Mac can't be reached.
      changes = { revision: this.state().data!.revision, others: [...(this.others ?? [])] };
    }
    const others = new Set(changes.others);
    const same = this.others && this.others.size === others.size && [...others].every((id) => this.others!.has(id));
    if (!same) this.others = others;
    if (changes.full) return this.load();
    if (changes.media) this.update((list) => this.apply(list, changes, since));
    else if (!same) this.set({ ...this.state() });
  }

  private apply(list: MediaList, { media = [], gone = [], groups, revision }: Changes, since: number): MediaList {
    const changed = new Map(this.withWaiting(media, since).map((m) => [m.id, m]));
    const known = new Set(list.media.map((m) => m.id));
    const kept = list.media.filter((m) => !gone.includes(m.id)).map((m) => changed.get(m.id) ?? m);
    const added = [...changed.values()].filter((m) => !known.has(m.id));
    return mergeLists(list, { ...list, revision, groups: groups ?? list.groups, media: added.length ? [...kept, ...added].sort(byTime) : kept });
  }
}
