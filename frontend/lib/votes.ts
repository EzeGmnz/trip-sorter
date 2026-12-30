import { ApiError, type Choice, type Decided, type SavedVote } from "./api";
import type { Change, Step } from "./media";

export type Storage = {
  get(key: string): string | null;
  set(key: string, value: string): void;
  remove(key: string): void;
  keys(): string[];
  /** Whether what's written now would still be there after the page is gone. */
  lasts(): boolean;
};

/** More than any one choice takes. */
const ROOM = "x".repeat(2000);

/** localStorage, falling back to memory when it's full or blocked. */
export function deviceStorage(): Storage {
  const memory = new Map<string, string>();
  const attempt = <T>(action: () => T, fallback: T) => {
    try {
      return action();
    } catch {
      return fallback;
    }
  };
  return {
    get: (key) => memory.get(key) ?? attempt(() => localStorage.getItem(key), null),
    set: (key, value) => {
      memory.delete(key);
      if (!attempt(() => (localStorage.setItem(key, value), true), false)) memory.set(key, value);
    },
    remove: (key) => {
      memory.delete(key);
      attempt(() => localStorage.removeItem(key), undefined);
    },
    keys: () => [...new Set([...memory.keys(), ...attempt(() => Object.keys(localStorage), [])])],
    lasts: () => attempt(() => (localStorage.setItem("trip-sorter:room", ROOM), localStorage.removeItem("trip-sorter:room"), true), false),
  };
}

const PREFIX = "trip-sorter:vote:";

/** How many choices wait on this device, whoever made them. */
export const allWaiting = () => deviceStorage().keys().filter((key) => key.startsWith(PREFIX)).length;

type Options = {
  person: number;
  send: (id: number, change: Change) => Promise<SavedVote>;
  /** Saves several votes in one request. Items that no longer exist are missing from the answer. */
  sendMany?: (votes: ({ id: number } & Change)[]) => Promise<Record<string, SavedVote>>;
  storage: Storage;
  /** Whether choices may wait here for hours. Then one that waited says what it was made over, so it can't take the place of a newer one. */
  away?: () => boolean;
  wait?: (failures: number) => number;
};

export type QueueState = { pending: number; failing: boolean };
type Saved = Change & { at: number };
/** A choice that wasn't taken: somebody else's decision stood, or a later one of their own, or the photo is gone. */
export type Stood = { id: number; change: Change; decided?: Decided; newer?: Choice | null; gone?: true; /** It waited here, so whoever made it may not remember. */ late: boolean };
type Entry = { id: number; key: string; raw: string; saved: Saved };
const TOGETHER = 200;

/** What the Mac needs to know of a change. */
const wire = ({ choice, tag, seen, undo, from, saw }: Change, late: boolean): Change => ({ choice, ...(tag && { tag }), ...(seen?.length && { seen }), ...(undo && { undo, ...(from !== undefined && { from }) }), ...(late && saw && { saw }) });

/**
 * Sends votes in order and keeps each in storage until the Mac confirms it. Several waiting votes go together.
 * Storage is read again before and after each request, so a newer vote on the same item always wins.
 */
export class VoteQueue {
  onSaved: (id: number, answer: SavedVote) => void = () => {};
  /** Every choice that came too late since the queue was last empty, told together. */
  onStood: (stood: Stood[]) => void = () => {};
  onRefused: (id: number, message: string) => void = () => {};
  /** A vote made in another tab. */
  onOther: (id: number, change: Change) => void = () => {};

  private snapshot: QueueState = { pending: 0, failing: false };
  private listeners = new Set<() => void>();
  private confirmed = new Map<number, Saved>();
  private waiting = new Set<number>();
  /** Made just now with the Mac there, and not tried in vain yet. */
  private fresh = new Set<number>();
  private running: Promise<void> | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private failures = 0;
  /** After the Mac fails on several votes at once, they go one at a time to find the one it can't handle. */
  private single = false;
  private stopped = false;
  private stood: Stood[] = [];
  private clock = 0;
  private prefix: string;

  constructor(private options: Options) {
    this.prefix = `${PREFIX}${options.person}:`;
    this.entries();
    this.update();
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  };

  state = () => this.snapshot;

  pending(): Map<number, Change> {
    return new Map(this.entries().map(({ id, saved }) => [id, saved]));
  }

  /** Whether a choice made now would outlive this page. Not on a phone that's full. */
  lasts() {
    return this.options.storage.lasts();
  }

  has(id: number) {
    return this.options.storage.get(this.prefix + id) !== null;
  }

  /** Votes a list requested at `since` may be missing: still waiting, or confirmed while it loaded. */
  newerThan(since: number): Map<number, Change> {
    const result = new Map<number, Change>();
    for (const [id, saved] of this.confirmed) if (saved.at >= since) result.set(id, saved);
    for (const [id, change] of this.pending()) result.set(id, change);
    return result;
  }

  push(id: number, change: Change) {
    this.pushAll([{ id, change }]);
  }

  pushAll(votes: { id: number; change: Change }[]) {
    votes.forEach(({ id, change }) => {
      if (!this.snapshot.failing && !this.waiting.has(id)) this.fresh.add(id);
      this.write(id, this.onto(id, change));
    });
    this.update();
    if (!this.snapshot.failing) this.kick();
  }

  /** Follows what another tab of this app stores or clears. */
  otherTab = (key: string | null, value: string | null) => {
    if (!key?.startsWith(this.prefix)) return;
    const id = Number(key.slice(this.prefix.length));
    if (!value) this.waiting.delete(id);
    else {
      this.waiting.add(id);
      this.onOther(id, JSON.parse(value) as Saved);
    }
    this.update();
  };

  kick = () => {
    if (this.stopped || this.running) return;
    clearTimeout(this.timer);
    this.running = this.run().finally(() => {
      this.running = null;
    });
  };

  /** Try to save everything now. False means some votes are still waiting. */
  async flush() {
    if (this.running) await this.running;
    if (this.snapshot.pending) this.kick();
    if (this.running) await this.running;
    return this.snapshot.pending === 0;
  }

  stop() {
    this.stopped = true;
    clearTimeout(this.timer);
  }

  /** What was chosen here and still waits, in order, with what it takes to undo each. */
  made(): Step[] {
    return this.entries().flatMap(({ id, saved: { choice, from = null, tag, back, undo, file } }) => (undo || !tag ? [] : { id, choice, previous: from, tag, back, file }));
  }

  /** A change that takes the place of one still waiting may also replace what that one did or was going to. */
  private onto(id: number, change: Change): Change {
    const raw = this.waiting.has(id) && this.options.storage.get(this.prefix + id);
    if (!raw) return change;
    const waiting = JSON.parse(raw) as Saved;
    const seen = [...(waiting.seen ?? []), ...(waiting.tag ? [waiting.tag] : []), ...(change.seen ?? [])];
    // Nobody knows if the one that waits got there, so what there was before it is still where this starts.
    return { ...change, ...(seen.length && { seen: [...new Set(seen)] }), from: waiting.from, saw: waiting.saw };
  }

  private write(id: number, change: Change) {
    this.clock = Math.max(Date.now(), this.clock + 1);
    this.options.storage.set(this.prefix + id, JSON.stringify({ ...change, at: this.clock } satisfies Saved));
    this.waiting.add(id);
  }

  private clear(id: number) {
    this.options.storage.remove(this.prefix + id);
    this.waiting.delete(id);
    this.fresh.delete(id);
  }

  private wire(id: number, change: Change) {
    return wire(change, this.late(id));
  }

  private late(id: number) {
    return !this.fresh.has(id) && !!this.options.away?.();
  }

  private entries() {
    const { storage } = this.options;
    const result: Entry[] = [];
    for (const key of storage.keys()) {
      if (!key.startsWith(this.prefix)) continue;
      const raw = storage.get(key);
      if (!raw) continue;
      try {
        result.push({ id: Number(key.slice(this.prefix.length)), key, raw, saved: JSON.parse(raw) });
      } catch {
        storage.remove(key);
      }
    }
    this.waiting = new Set(result.map((r) => r.id));
    return result.sort((a, b) => a.saved.at - b.saved.at);
  }

  private update(failing = this.snapshot.failing) {
    const pending = this.waiting.size;
    this.snapshot = { pending, failing: failing && pending > 0 };
    this.listeners.forEach((listener) => listener());
  }

  private async run() {
    const { storage, send, wait = (n) => Math.min(15000, 1000 * 2 ** (n - 1)) } = this.options;
    for (let batch = this.entries(); batch.length && !this.stopped; batch = this.entries()) {
      if (batch.length > 1 && this.options.sendMany && !this.single) {
        if (await this.runMany(batch.slice(0, TOGETHER), wait)) continue;
        return;
      }
      for (const { id, key, raw, saved } of batch) {
        if (this.stopped) return;
        // Changed or already sent by another tab since the batch was read.
        if (storage.get(key) !== raw) continue;
        try {
          const answer = await send(id, this.wire(id, saved));
          this.failures = 0;
          this.weigh(id, saved, answer);
          const latest = storage.get(key) === raw;
          if (latest) {
            this.clear(id);
            this.confirmed.set(id, { ...saved, at: Date.now() });
          }
          this.update(false);
          if (latest) this.onSaved(id, answer);
        } catch (e) {
          const status = e instanceof ApiError ? e.status : 0;
          if (status === 401) return;
          if (status >= 400 && status < 500) {
            const gone = status === 404 && this.late(id);
            if (storage.get(key) === raw) this.clear(id);
            this.update();
            if (gone) this.stood.push({ id, change: saved, late: true, gone });
            else this.onRefused(id, (e as ApiError).message);
            continue;
          }
          // Move it to the back, so one item the Mac can't handle doesn't hold up the rest.
          if (status >= 500 && storage.get(key) === raw) this.write(id, saved);
          this.failed(wait);
          return;
        }
      }
    }
    this.single = false;
    this.update(false);
    if (this.stood.length) this.onStood(this.stood.splice(0));
  }

  private failed(wait: (failures: number) => number) {
    this.fresh.clear();
    this.failures += 1;
    this.update(true);
    this.timer = setTimeout(this.kick, wait(this.failures));
  }

  private weigh(id: number, change: Change, { votes, split, newer }: SavedVote) {
    // Chosen and undone before it ever got there, so nobody misses anything.
    if (change.undo && change.from !== undefined && change.from === change.choice) return;
    const late = this.late(id);
    if (newer) this.stood.push({ id, change, late, newer: votes[this.options.person] ?? null });
    else if (split?.kept && split.decided && (change.undo || split.decided.choice !== change.choice)) this.stood.push({ id, change, late, decided: split.decided });
  }

  /** Returns false when it has to stop and try again later. */
  private async runMany(batch: Entry[], wait: (failures: number) => number) {
    const { storage, sendMany } = this.options;
    try {
      const answers = await sendMany!(batch.map(({ id, saved }) => ({ id, ...this.wire(id, saved) })));
      this.failures = 0;
      for (const { id, saved } of batch)
        if (answers[id]) this.weigh(id, saved, answers[id]);
        else if (this.late(id)) this.stood.push({ id, change: saved, late: true, gone: true });
      const done = batch.filter(({ key, raw }) => storage.get(key) === raw);
      for (const { id, saved } of done) {
        this.clear(id);
        this.confirmed.set(id, { ...saved, at: Date.now() });
      }
      this.update(false);
      for (const { id } of done) if (answers[id]) this.onSaved(id, answers[id]);
      return true;
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      if (status === 401) return false;
      if (status >= 400) this.single = true;
      if (status >= 400 && status < 500) return true;
      this.failed(wait);
      return false;
    }
  }
}
