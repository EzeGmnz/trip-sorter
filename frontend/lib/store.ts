import { type ApiError } from "./api";

const FRESH = 2000;

export type Loaded<T> = { data?: T; error?: ApiError };

/** A value from the Mac, shared by every screen that shows it. */
export class Store<T> {
  private snapshot: Loaded<T> = {};
  private listeners = new Set<() => void>();
  private requests = 0;
  private loading: Promise<void> | null = null;
  private loadedAt = 0;

  constructor(
    private fetcher: () => Promise<T>,
    /** Combines a new value with the one on screen, so unchanged parts can stay. */
    private merge: (before: T, after: T) => T = (_, after) => after,
  ) {}

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  };

  state = () => this.snapshot;

  set(snapshot: Loaded<T>) {
    this.snapshot = snapshot;
    this.listeners.forEach((listener) => listener());
  }

  update(change: (data: T) => T) {
    const before = this.snapshot.data;
    if (!before) return;
    const data = change(before);
    if (data !== before) this.set({ ...this.snapshot, data });
  }

  load = (): Promise<void> => {
    const request = ++this.requests;
    const loading = this.fetcher()
      .then(
        (after) => {
          if (request !== this.requests) return;
          this.loadedAt = Date.now();
          const { data: before, error } = this.snapshot;
          const data = before ? this.merge(before, after) : after;
          if (data !== before || error) this.set({ data });
        },
        (e) => {
          if (request === this.requests) this.set({ data: this.snapshot.data, error: e as ApiError });
        },
      )
      .finally(() => {
        if (this.loading === loading) this.loading = null;
      });
    this.loading = loading;
    return loading;
  };

  /** Loads unless that's already happening or just did. Several things can ask at once when someone comes back. */
  refresh = (): Promise<void> => this.loading ?? (Date.now() - this.loadedAt < FRESH ? Promise.resolve() : this.load());
}
