import { useSyncExternalStore } from "react";

/**
 * What this phone keeps to sort without Wi-Fi, and whether the Mac can be reached. `take.ts` brings it here, and `public/sw.js` shows it.
 * Without a trip that was taken along none of this does anything.
 */
export type Kept = { name: string; photos: number; videos: number; /** Videos can play, and don't only show a picture. */ clips: boolean; bytes: number; ready: boolean; /** When it was last brought up to date. */ at: number };
/** `me` is whose it is. Nobody else who signs in here gets to see it. */
export type Taken = { me: number; trips: Record<string, Kept> };

const KEY = "trip-sorter:taken";
/** All of it is in caches that start like this. The service worker has the same names. */
const OURS = "trip-sorter:";
export const APP = `${OURS}app`;
export const cacheOf = (trip: number) => `${OURS}trip:${trip}`;

/** How long the Mac gets to answer before this phone goes on without it. */
export const PATIENCE = 3000;
const AGAIN = 5000;

export const AWAY = "That needs your Mac. It works again once you're back on its Wi-Fi.";

let known: Taken | null | undefined;
let away = false;
/** Ends what's still waiting for the Mac once it's clear that it won't answer. */
let waiting = new AbortController();
let timer: ReturnType<typeof setTimeout> | undefined;
let asking: Promise<boolean> | undefined;
const listeners = new Set<() => void>();
const changed = () => listeners.forEach((listener) => listener());

function read(): Taken | null {
  try {
    const found = JSON.parse(localStorage.getItem(KEY) ?? "null") as Taken | null;
    return found && Object.keys(found.trips).length ? found : null;
  } catch {
    return null;
  }
}

/** What's here, or nothing. */
export const taken = () => (known === undefined && typeof window !== "undefined" ? (known = read()) : (known ?? null));
export const isAway = () => away;
export const leaving = () => waiting.signal;

export function note(me: number, trip: number, kept: Kept | null) {
  // Another tab may have written since.
  const trips = { ...read()?.trips };
  if (kept) trips[trip] = kept;
  else delete trips[trip];
  known = Object.keys(trips).length ? { me, trips } : null;
  if (known) localStorage.setItem(KEY, JSON.stringify(known));
  else localStorage.removeItem(KEY);
  changed();
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  const other = (e: StorageEvent) => {
    if (e.key !== KEY && e.key !== null) return;
    known = undefined;
    listener();
  };
  window.addEventListener("storage", other);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", other);
  };
};

export const useTaken = () => useSyncExternalStore(subscribe, taken, () => null);
export const useAway = () => useSyncExternalStore(subscribe, isAway, () => false);

/** Whether the Mac answers at all. Several requests that fail at once ask only once. */
const answers = () =>
  (asking ??= fetch("/api/me", { cache: "no-store", signal: AbortSignal.timeout(PATIENCE) })
    .then(
      ({ status }) => status < 500,
      () => false,
    )
    .finally(() => {
      asking = undefined;
    }));

async function look() {
  clearTimeout(timer);
  if (!away) return;
  if (!document.hidden && (await answers())) {
    away = false;
    waiting = new AbortController();
    window.removeEventListener("online", look);
    document.removeEventListener("visibilitychange", look);
    changed();
  } else {
    clearTimeout(timer);
    timer = setTimeout(look, AGAIN);
  }
}

/** After a request that got no answer, which for `sure` is all there is to know. Says whether this phone is on its own now, and from then on it looks for the Mac by itself. */
export async function lost(sure = false): Promise<boolean> {
  if (!taken() || away) return away;
  if (!sure && (await answers())) return false;
  if (!away) {
    away = true;
    waiting.abort();
    window.addEventListener("online", look);
    document.addEventListener("visibilitychange", look);
    timer = setTimeout(look, AGAIN);
    changed();
  }
  return true;
}

/** What the Mac last said to this, if it's here. */
export async function fromPhone<T>(path: string): Promise<T | undefined> {
  const found = await caches.match(`/api/${path}`);
  return found && ((await found.json()) as T);
}

/** Removes a trip from this phone, or everything. Choices that still wait for the Mac aren't part of it, and stay until they're sent. */
export async function forget(trip?: number) {
  const here = taken();
  if (trip !== undefined && here) note(here.me, trip, null);
  const all = trip === undefined || !taken();
  if (all) {
    known = null;
    localStorage.removeItem(KEY);
    changed();
  }
  if (!("caches" in window)) return;
  for (const name of await caches.keys()) if (all ? name.startsWith(OURS) : name === cacheOf(trip)) await caches.delete(name);
  if (all) for (const worker of await navigator.serviceWorker.getRegistrations()) await worker.unregister();
}
