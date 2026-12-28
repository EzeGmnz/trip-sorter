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
  storage: Storage;
  wait?: (failures: number) => number;
};

export type QueueState = { pending: number; failing: boolean };
type Saved = { choice: Choice | null; at: number };

/**
 * Sends votes one at a time and keeps each in storage until the Mac confirms it.
 * Storage is read again before and after each request, so a newer vote on the same item always wins.
 */
export class VoteQueue {
  onSaved: (id: number, votes: Votes) => void = () => {};
  onRefused: (id: number, message: string) => void = () => {};

  private snapshot: QueueState = { pending: 0, failing: false };
  private listeners = new Set<() => void>();
  private confirmed = new Map<number, Saved>();
  private running: Promise<void> | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private failures = 0;
  private stopped = false;
  private clock = 0;
  private prefix: string;

  constructor(private options: Options) {
    this.prefix = `trip-sorter:vote:${options.person}:`;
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
    this.write(id, choice);
    this.update();
    if (!this.snapshot.failing) this.kick();
  }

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
  }

  private entries() {
    const { storage } = this.options;
    const result: { id: number; key: string; raw: string; saved: Saved }[] = [];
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
    return result.sort((a, b) => a.saved.at - b.saved.at);
  }

  private update(failing = this.snapshot.failing) {
    const pending = this.entries().length;
    this.snapshot = { pending, failing: failing && pending > 0 };
    this.listeners.forEach((listener) => listener());
  }

  private async run() {
    const { storage, send, wait = (n) => Math.min(15000, 1000 * 2 ** (n - 1)) } = this.options;
    for (let next = this.entries()[0]; next && !this.stopped; next = this.entries()[0]) {
      const { id, key, raw, saved } = next;
      try {
        const votes = await send(id, saved.choice);
        this.failures = 0;
        if (storage.get(key) === raw) {
          storage.remove(key);
          this.confirmed.set(id, { choice: saved.choice, at: Date.now() });
          this.update(false);
          this.onSaved(id, votes);
        } else {
          this.update(false);
        }
      } catch (e) {
        const status = e instanceof ApiError ? e.status : 0;
        if (status === 401) return;
        if (status >= 400 && status < 500) {
          if (storage.get(key) === raw) storage.remove(key);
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
}
