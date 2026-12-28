import { ApiError, type Choice, type Votes } from "./api";

export type Storage = {
  get(key: string): string | null;
  set(key: string, value: string): void;
  remove(key: string): void;
  keys(): string[];
};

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
  };
}

type Options = {
  person: number;
  send: (id: number, choice: Choice | null) => Promise<Votes>;
  /** Saves several votes in one request. Items that no longer exist are missing from the answer. */
  sendMany?: (votes: { id: number; choice: Choice | null }[]) => Promise<Record<string, Votes>>;
  storage: Storage;
  wait?: (failures: number) => number;
};

export type QueueState = { pending: number; failing: boolean };
type Saved = { choice: Choice | null; at: number };
type Entry = { id: number; key: string; raw: string; saved: Saved };
const TOGETHER = 200;

/**
 * Sends votes in order and keeps each in storage until the Mac confirms it. Several waiting votes go together.
 * Storage is read again before and after each request, so a newer vote on the same item always wins.
 */
export class VoteQueue {
  onSaved: (id: number, votes: Votes) => void = () => {};
  onRefused: (id: number, message: string) => void = () => {};
  /** A vote made in another tab. */
  onOther: (id: number, choice: Choice | null) => void = () => {};

  private snapshot: QueueState = { pending: 0, failing: false };
  private listeners = new Set<() => void>();
  private confirmed = new Map<number, Saved>();
  private waiting = new Set<number>();
  private running: Promise<void> | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private failures = 0;
  /** After the Mac fails on several votes at once, they go one at a time to find the one it can't handle. */
  private single = false;
  private stopped = false;
  private clock = 0;
  private prefix: string;

  constructor(private options: Options) {
    this.prefix = `trip-sorter:vote:${options.person}:`;
    this.entries();
    this.update();
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  };

  state = () => this.snapshot;

  pending(): Map<number, Choice | null> {
    return new Map(this.entries().map(({ id, saved }) => [id, saved.choice]));
  }

  has(id: number) {
    return this.options.storage.get(this.prefix + id) !== null;
  }

  /** Votes a list requested at `since` may be missing: still waiting, or confirmed while it loaded. */
  newerThan(since: number): Map<number, Choice | null> {
    const result = new Map<number, Choice | null>();
    for (const [id, saved] of this.confirmed) if (saved.at >= since) result.set(id, saved.choice);
    for (const [id, choice] of this.pending()) result.set(id, choice);
    return result;
  }

  push(id: number, choice: Choice | null) {
    this.pushAll([{ id, choice }]);
  }

  pushAll(votes: { id: number; choice: Choice | null }[]) {
    votes.forEach((v) => this.write(v.id, v.choice));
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
      this.onOther(id, (JSON.parse(value) as Saved).choice);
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

  private write(id: number, choice: Choice | null) {
    this.clock = Math.max(Date.now(), this.clock + 1);
    this.options.storage.set(this.prefix + id, JSON.stringify({ choice, at: this.clock } satisfies Saved));
    this.waiting.add(id);
  }

  private clear(id: number) {
    this.options.storage.remove(this.prefix + id);
    this.waiting.delete(id);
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
          const votes = await send(id, saved.choice);
          this.failures = 0;
          const latest = storage.get(key) === raw;
          if (latest) {
            this.clear(id);
            this.confirmed.set(id, { choice: saved.choice, at: Date.now() });
          }
          this.update(false);
          if (latest) this.onSaved(id, votes);
        } catch (e) {
          const status = e instanceof ApiError ? e.status : 0;
          if (status === 401) return;
          if (status >= 400 && status < 500) {
            if (storage.get(key) === raw) this.clear(id);
            this.update();
            this.onRefused(id, (e as ApiError).message);
            continue;
          }
          // Move it to the back, so one item the Mac can't handle doesn't hold up the rest.
          if (status >= 500 && storage.get(key) === raw) this.write(id, saved.choice);
          this.failures += 1;
          this.update(true);
          this.timer = setTimeout(this.kick, wait(this.failures));
          return;
        }
      }
    }
    this.single = false;
    this.update(false);
  }

  /** Returns false when it has to stop and try again later. */
  private async runMany(batch: Entry[], wait: (failures: number) => number) {
    const { storage, sendMany } = this.options;
    try {
      const votes = await sendMany!(batch.map(({ id, saved }) => ({ id, choice: saved.choice })));
      this.failures = 0;
      const done = batch.filter(({ key, raw }) => storage.get(key) === raw);
      for (const { id, saved } of done) {
        this.clear(id);
        this.confirmed.set(id, { choice: saved.choice, at: Date.now() });
      }
      this.update(false);
      for (const { id } of done) if (votes[id]) this.onSaved(id, votes[id]);
      return true;
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      if (status === 401) return false;
      if (status >= 400) this.single = true;
      if (status >= 400 && status < 500) return true;
      this.failures += 1;
      this.update(true);
      this.timer = setTimeout(this.kick, wait(this.failures));
      return false;
    }
  }
}
