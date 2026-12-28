import { type ApiError } from "./api";

export type Loaded<T> = { data?: T; error?: ApiError };

/** A value from the Mac, shared by every screen that shows it. */
export class Store<T> {
  private snapshot: Loaded<T> = {};
  private listeners = new Set<() => void>();
  private request = 0;

  constructor(private fetcher: () => Promise<T>) {}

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
    if (this.snapshot.data) this.set({ ...this.snapshot, data: change(this.snapshot.data) });
  }

  load = async () => {
    const request = ++this.request;
    try {
      const data = await this.fetcher();
      if (request === this.request) this.set({ data });
    } catch (e) {
      if (request === this.request) this.set({ data: this.snapshot.data, error: e as ApiError });
    }
  };
}
