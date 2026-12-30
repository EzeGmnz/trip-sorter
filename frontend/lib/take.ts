import { api, ApiError, fileUrl, type Item, type MediaList, type Person, type Trip, type TripRow, type TripSize } from "./api";
import { APP, cacheOf, forget, isAway, note, taken, type Kept } from "./taken";

/** Brings a trip to this phone and keeps it up to date. Only a page that came over HTTPS can do this. */

const AT_ONCE = 4;
export const FULL = "This phone is full. Make some room on it, then go on.";
const STATIC = /static\/[\w\-.~%/@]+?\.(?:js|css|woff2?)/g;

type Step = (done: number, total: number) => void;

const json = (data: unknown) => new Response(JSON.stringify(data), { headers: { "Content-Type": "application/json" } });
const addressOf = ({ url }: Request) => new URL(url).pathname + new URL(url).search;

/** Everything one item needs: a picture, and for a video its clip if those come along. */
export const filesOf = (item: Item, clips: boolean) => (item.error ? [] : item.kind === "photo" ? [fileUrl(item, "phone")] : [fileUrl(item, "frame2"), ...(clips ? [fileUrl(item, "play")] : [])]);

/** What may stay on a phone that isn't the owner's: nobody's votes but their own. A split deck's decisions are everyone's. */
export const forPhone = (list: MediaList, me: number, owner: boolean): MediaList => (owner ? list : { ...list, media: list.media.map((m) => ({ ...m, votes: m.votes[me] ? { [me]: m.votes[me] } : {} })) });

/** Without tasks and problems, which are old by the time they're read and can name folders on the Mac. */
const tripForPhone = (trip: Trip): Trip => ({ ...trip, jobs: [], notices: [], shares_folder: [], sources: trip.sources.map((s) => ({ ...s, problems: [], again: false })) });

async function put(cache: Cache, address: string, response: Response) {
  try {
    await cache.put(address, response);
  } catch (e) {
    throw e instanceof DOMException && e.name === "QuotaExceededError" ? new ApiError(0, FULL) : e;
  }
}

async function get(address: string, signal?: AbortSignal, headers?: Record<string, string>) {
  try {
    return await fetch(address, { signal, headers });
  } catch (e) {
    if (signal?.aborted) throw e;
    throw new ApiError(0, "The connection to your Mac was lost. What's here already stays, so go on when it's back.");
  }
}

/** The pages themselves, with every script and style they name. */
async function pages(trips: string[]) {
  const cache = await caches.open(APP);
  const here = new Set((await cache.keys()).map(addressOf));
  const wanted = new Set<string>();
  for (const page of ["/", "/offline", ...trips.flatMap((id) => [`/trips/${id}`, `/trips/${id}/sort`, `/trips/${id}/take`])]) {
    const response = await get(page);
    if (!response.ok) throw new ApiError(response.status, "Something went wrong on your Mac. Try again.");
    let text = await response.clone().text();
    // A page of a trip comes in two parts, and the first asks for the other itself.
    const rest = /location\.pathname\+'(\?_rsc=[\w-]+)'.{0,80}?headers:(\{[^}]*\})/.exec(text);
    if (rest) {
      const other = await get(page + rest[1], undefined, JSON.parse(rest[2].replaceAll("'", '"')));
      if (!other.ok) throw new ApiError(other.status, "Something went wrong on your Mac. Try again.");
      text += await other.clone().text();
      await put(cache, page + rest[1], other);
      wanted.add(page + rest[1]);
    }
    // Scripts name others without the first part of their address.
    const needs = [...new Set(text.match(STATIC))].map((path) => `/_next/${path}`);
    for (const address of needs) {
      wanted.add(address);
      if (here.has(address)) continue;
      const file = await get(address);
      if (!file.ok) throw new ApiError(file.status, "The app was just updated on your Mac. Try again.");
      await put(cache, address, file);
      here.add(address);
    }
    // After all it needs, so a page that's here always works.
    await put(cache, page, response);
    wanted.add(page);
  }
  for (const address of here) if (!wanted.has(address) && !address.startsWith("/api/")) await cache.delete(address);
}

/** The pictures of a list, and then the list itself. It never names one that isn't here. */
async function fill(trip: number, list: MediaList, clips: boolean, me: Person, onStep?: Step, signal?: AbortSignal) {
  const cache = await caches.open(cacheOf(trip));
  const here = new Set((await cache.keys()).map(addressOf));
  const wanted = list.media.flatMap((m) => filesOf(m, clips));
  const missing = wanted.filter((address) => !here.has(address));
  let done = wanted.length - missing.length;
  onStep?.(done, wanted.length);
  const line = missing.values();
  const work = async () => {
    for (const address of line) {
      signal?.throwIfAborted();
      const response = await get(address, signal);
      // Whatever has no picture on the Mac has none here either.
      if (response.ok) await put(cache, address, response);
      else if (response.status !== 404) throw new ApiError(response.status, "Something went wrong on your Mac. What's here already stays, so try again.");
      onStep?.(++done, wanted.length);
    }
  };
  await Promise.all(Array.from({ length: AT_ONCE }, work));
  await put(cache, `/api/trips/${trip}/media`, json(forPhone(list, me.id, me.role === "owner")));
  const now = new Set([...wanted, `/api/trips/${trip}/media`, `/api/trips/${trip}`]);
  for (const address of here) if (!now.has(address)) await cache.delete(address);
}

/** One at a time, because they'd clear away what the other just brought. */
let line: Promise<unknown> = Promise.resolve();
const inLine = <T>(action: () => Promise<T>): Promise<T> => {
  const next = line.then(action, action);
  line = next.catch(() => {});
  return next;
};

async function bring(trip: number, clips: boolean, me: Person, onStep?: Step, signal?: AbortSignal) {
  const before = taken()?.trips[trip];
  try {
    await bringAll(trip, clips, me, onStep, signal);
  } catch (e) {
    // What was here before still is, and this says what.
    if (before?.ready && taken()?.trips[trip]) note(me.id, trip, before);
    throw e;
  }
}

async function bringAll(trip: number, clips: boolean, me: Person, onStep?: Step, signal?: AbortSignal) {
  const [about, size, { trips }] = await Promise.all([api<Trip>(`trips/${trip}`), api<TripSize>(`trips/${trip}/size`), api<{ trips: TripRow[] }>("trips")]);
  const list = await api<MediaList>(`trips/${trip}/media`);
  const videos = list.media.filter((m) => m.kind === "video" && !m.error).length;
  const kept: Kept = { name: about.name, photos: list.media.filter((m) => !m.error).length - videos, videos, clips, bytes: size.photos + (clips ? size.videos : 0), ready: !!taken()?.trips[trip]?.ready, at: Date.now() };
  // Known from the start, so signing out clears it also when it stopped halfway.
  note(me.id, trip, kept);
  const all = Object.keys(taken()!.trips);
  await pages(all);
  await fill(trip, list, clips, me, onStep, signal);
  await put(await caches.open(cacheOf(trip)), `/api/trips/${trip}`, json(tripForPhone(about)));
  const app = await caches.open(APP);
  await put(app, "/api/me", json(me));
  await put(app, "/api/trips", json({ trips: trips.filter((t) => all.includes(String(t.id))) }));
  // Removed, or signed out, while it was on its way.
  if (!taken()?.trips[trip]) return forget(trip);
  note(me.id, trip, { ...kept, ready: true, at: Date.now() });
}

export async function take(trip: number, clips: boolean, me: Person, onStep: Step, signal: AbortSignal) {
  const size = await api<TripSize>(`trips/${trip}/size`);
  // Safari only says yes to an app on the Home Screen. `lasts` tells which it was.
  await navigator.storage.persist?.().catch(() => false);
  const { quota = Infinity, usage = 0 } = (await navigator.storage.estimate?.()) ?? {};
  if (!taken()?.trips[trip] && quota - usage < 1.1 * (size.photos + (clips ? size.videos : 0))) throw new ApiError(0, FULL);
  await navigator.serviceWorker.register("/sw.js");
  await navigator.serviceWorker.ready;
  await inLine(() => bring(trip, clips, me, onStep, signal));
}

/** Whether Safari promised to keep it. */
export const lasts = async () => (await navigator.storage?.persisted?.().catch(() => false)) ?? false;

/** Brings every trip that's here up to date, and removes those that are gone from the Mac. */
export async function renew(me: Person) {
  for (const [id, { clips }] of Object.entries(taken()?.trips ?? {}))
    await inLine(async () => {
      if (isAway() || !taken()?.trips[id]) return;
      if (!(await caches.has(cacheOf(Number(id))))) return forget(Number(id));
      await bring(Number(id), clips, me);
    }).catch(async (e) => {
      if (e instanceof ApiError && e.status === 404) await forget(Number(id));
    });
}

/** Keeps what's here as new as what's on screen, choices too, or somebody would sort the same photos again on the way. */
export const keep = (trip: number, list: MediaList, me: Person) =>
  inLine(async () => {
    const kept = taken()?.trips[trip];
    if (kept?.ready && !isAway()) await fill(trip, list, kept.clips, me);
  }).catch(() => {});
