"use client";

import { useParams, usePathname, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useEffectEvent, useMemo, useRef, useState, useSyncExternalStore, type RefObject } from "react";
import { useSession, type Session } from "@/components/App";
import { api, type Choice, type MediaList, type Trip, type Turned } from "./api";
import { filterQuery, parseFilter, type Filter } from "./filter";
import { byTime, reuseItems, withVote } from "./media";
import { Store } from "./store";

const trips = new Map<number, Store<Trip>>();
const lists = new Map<number, Store<MediaList>>();

const once = <T>(map: Map<number, Store<T>>, id: number, create: () => Store<T>) => {
  if (!map.has(id)) map.set(id, create());
  return map.get(id)!;
};

const tripStore = (id: number) => once(trips, id, () => new Store(() => api<Trip>(`trips/${id}`)));

const mergeLists = (before: MediaList, after: MediaList): MediaList => {
  const media = reuseItems(before.media, after.media);
  const groups = JSON.stringify(before.groups) === JSON.stringify(after.groups) ? before.groups : after.groups;
  return media === before.media && groups === before.groups ? before : { ...after, media, groups };
};

export const mediaStore = (id: number, { me, owner, queue }: Session) =>
  once(
    lists,
    id,
    () =>
      new Store(async () => {
        const since = Date.now();
        const list = await api<MediaList>(`trips/${id}/media`);
        const newer = queue.newerThan(since);
        const media = list.media.map((item) => (newer.has(item.id) ? withVote(item, me.id, newer.get(item.id)!, owner) : item));
        return { ...list, media: media.sort(byTime) };
      }, mergeLists),
  );

export function eachList(action: (store: Store<MediaList>) => void) {
  lists.forEach(action);
}

/**
 * Next keeps recent pages alive in the background, where useParams follows whatever page is showing.
 * A page never changes trips, so the first answer is the right one.
 */
export function useTripId() {
  const { id } = useParams<{ id: string }>();
  return useState(() => Number(id))[0];
}

export function useStore<T>(store: Store<T>) {
  return useSyncExternalStore(store.subscribe, store.state, store.state);
}

/** Loads now and whenever someone comes back to the page. */
export function useLoadWhenVisible(load: () => void) {
  useEffect(() => {
    const visible = () => {
      if (!document.hidden) load();
    };
    visible();
    document.addEventListener("visibilitychange", visible);
    window.addEventListener("focus", visible);
    return () => {
      document.removeEventListener("visibilitychange", visible);
      window.removeEventListener("focus", visible);
    };
  }, [load]);
}

export const isActive = (job: { state: string }) => job.state === "queued" || job.state === "running";

export function useTrip(id: number) {
  const store = tripStore(id);
  const { data, error } = useStore(store);
  const busy = data?.jobs.some(isActive) ?? false;
  useLoadWhenVisible(store.refresh);
  useEffect(() => {
    if (!busy) return;
    let timer: ReturnType<typeof setTimeout>;
    const again = () => {
      timer = setTimeout(async () => {
        if (!document.hidden) await store.load();
        again();
      }, 1500);
    };
    again();
    return () => clearTimeout(timer);
  }, [busy, store]);
  return { trip: data, error, busy, reload: store.load };
}

export type Vote = { id: number; choice: Choice | null };

export function useMedia(id: number) {
  const session = useSession();
  const store = mediaStore(id, session);
  const { data, error } = useStore(store);
  useLoadWhenVisible(store.refresh);
  const { me, owner, queue } = session;
  const voteAll = useCallback(
    (votes: Vote[]) => {
      const choices = new Map(votes.map((v) => [v.id, v.choice]));
      store.update((list) => ({ ...list, media: list.media.map((m) => (choices.has(m.id) ? withVote(m, me.id, choices.get(m.id)!, owner) : m)) }));
      queue.pushAll(votes);
    },
    [store, me.id, owner, queue],
  );
  const vote = useCallback((itemId: number, choice: Choice | null) => voteAll([{ id: itemId, choice }]), [voteAll]);
  const byId = useMemo(() => new Map(data?.media.map((m) => [m.id, m])), [data]);
  return { items: data?.media, groups: data?.groups, byId, error, reload: store.load, vote, voteAll };
}

const NONE: ReadonlySet<number> = new Set();
const AT_ONCE = 40;

/**
 * Turns photos. Presses wait their turn, so each one counts. `checking` names the filter while it shows
 * photos to check, and turned ones are held in it until that filter changes.
 */
export function useTurn(id: number, checking: string | null) {
  const session = useSession();
  const { notify } = session;
  const store = mediaStore(id, session);
  const line = useRef<Promise<unknown>>(Promise.resolve());
  const [waiting, setWaiting] = useState(0);
  const [held, setHeld] = useState<{ filter: string | null; ids: ReadonlySet<number> }>({ filter: null, ids: NONE });

  /** Resolves to how many photos changed, or to nothing if it failed. */
  const send = useCallback(
    (path: string, body: object) => {
      setWaiting((n) => n + 1);
      const sent = line.current.then(async () => {
        try {
          const { media } = await api<{ media: Turned[] }>(path, body);
          const changes = new Map(media.map((m) => [m.id, m]));
          store.update((list) => ({ ...list, media: list.media.map((m) => (changes.has(m.id) ? { ...m, ...changes.get(m.id) } : m)) }));
          return media.length;
        } catch (e) {
          notify(e);
        } finally {
          setWaiting((n) => n - 1);
        }
      });
      line.current = sent;
      return sent;
    },
    [store, notify],
  );

  /** Quarter turns to the right. None confirms that guessed photos are already right. */
  const turn = useCallback(
    async (ids: number[], turns: 0 | 1 | 2 | 3) => {
      if (checking !== null)
        setHeld((h) => {
          const before = h.filter === checking ? [...h.ids] : [];
          return { filter: checking, ids: new Set(turns ? [...before, ...ids] : before.filter((i) => !ids.includes(i))) };
        });
      const parts: Promise<number | undefined>[] = [];
      for (let i = 0; i < ids.length; i += AT_ONCE) parts.push(send("media/rotate", { ids: ids.slice(i, i + AT_ONCE), turns }));
      return (await Promise.all(parts)).every((n) => n !== undefined);
    },
    [send, checking],
  );

  const turnNeighbors = useCallback((mediaId: number, turns: number, earlier: boolean) => send(`media/${mediaId}/rotate`, { turns, earlier }), [send]);

  return { turn, turnNeighbors, turning: waiting > 0, held: checking !== null && held.filter === checking ? held.ids : NONE };
}

/** Lets a frame of a Live Photo stand for it, or the photo itself again with null. Says whether it worked. */
export function useFrame(id: number) {
  const store = mediaStore(id, useSession());
  const { busy, run } = useAction();
  const pick = async (mediaId: number, seconds: number | null) =>
    !!(await run(async () => {
      const { media } = await api<{ media: Turned[] }>(`media/${mediaId}/frame`, { seconds }, { timeout: 30000 });
      store.update((list) => ({ ...list, media: list.media.map((m) => (m.id === mediaId ? { ...m, ...media[0] } : m)) }));
      return true;
    }));
  return { pick, busy };
}

type Query = { shown: string; seen: string; written: string[]; here: boolean };

const readAddress = () => decodeURIComponent(new URLSearchParams(window.location.search).toString());

/**
 * This page's part of the address after "?", kept while another page is showing.
 * Writing shows at once: the router only reports the new address a moment later, and until then
 * checkboxes would flick back. Nothing navigates, so Back still leaves the page.
 */
export function useQuery(path: string) {
  const query = decodeURIComponent(useSearchParams().toString());
  const here = usePathname() === path;
  const [state, setState] = useState<Query>(() => ({ shown: here ? query : "", seen: here ? query : "", written: [], here }));
  if (state.here !== here) setState(here ? { shown: query, seen: query, written: [], here } : { ...state, here });
  else if (here && state.seen !== query) {
    // An address written here is old news by the time the router reports it.
    const ours = state.written.indexOf(query);
    setState({ here, shown: ours < 0 ? query : state.shown, seen: query, written: ours < 0 ? [] : state.written.slice(ours + 1) });
  }
  useEffect(() => {
    // Going back right after a write can cancel out before the router reports either.
    const back = () => {
      if (window.location.pathname === path) setState((s) => ({ ...s, shown: readAddress() }));
    };
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, [path]);
  const write = useCallback((next: string, push = false) => {
    window.history[push ? "pushState" : "replaceState"](null, "", next ? `?${next}` : window.location.pathname);
    setState((s) => ({ ...s, shown: next, written: next === (s.written.at(-1) ?? s.seen) ? s.written : [...s.written, next] }));
  }, []);
  return [state.shown, write] as const;
}

/** The filter lives in the address, so refresh, Back and links keep it. */
export function useFilter(path: string, usual: Filter, owner: boolean) {
  const [query, write] = useQuery(path);
  const filter = useMemo(() => {
    const parsed = parseFilter(query, usual);
    return owner ? parsed : { ...parsed, disagree: false };
  }, [query, usual, owner]);
  const change = useCallback(
    // Reads the address again, so two quick changes build on each other.
    (changes: (now: Filter) => Partial<Filter>) => {
      const now = parseFilter(window.location.search, usual);
      write(filterQuery({ ...now, ...changes(now) }, usual));
    },
    [usual, write],
  );
  return { filter, change, query, write };
}

/** Loads the media again each time a task finishes, or more photos are ready to sort. */
export function useReloadAfterJobs(trip: Trip | undefined, reload: () => void) {
  const finished = trip && [trip.ready, ...trip.jobs.filter((j) => !isActive(j)).map((j) => j.id)].join();
  const seen = useRef<string>(undefined);
  const reloadNow = useEffectEvent(reload);
  useEffect(() => {
    if (seen.current !== undefined && finished !== seen.current) reloadNow();
    seen.current = finished;
  }, [finished]);
}

/** Keys for the whole screen. While a dialog is open only its own keys work. */
export function useKeys(handler: (e: KeyboardEvent) => void, inDialog = false) {
  const onKey = useEffectEvent((e: KeyboardEvent) => {
    const target = e.target as HTMLElement;
    if (e.defaultPrevented || inDialog !== !!document.querySelector("dialog[open]") || target.closest?.("input, textarea, select")) return;
    // Space and Enter belong to a control reached with Tab.
    if ((e.key === " " || e.key === "Enter") && target.closest?.("button, a")) return;
    handler(e);
  });
  useEffect(() => {
    const listener = (e: KeyboardEvent) => onKey(e);
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, []);
}

export const isUndo = (e: KeyboardEvent) => e.key.toLowerCase() === "z" && !e.shiftKey && !e.altKey;
export const hasModifier = (e: KeyboardEvent) => e.metaKey || e.ctrlKey || e.altKey;

export function useSize(ref: RefObject<HTMLElement | null>) {
  const [size, setSize] = useState({ w: 0, h: 0 });
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(() => setSize({ w: element.clientWidth, h: element.clientHeight }));
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref]);
  return size;
}

/** Runs a request while showing that it's busy, and keeps its error to show nearby. */
export function useAction() {
  const { notify } = useSession();
  const [busy, setBusy] = useState(false);
  const run = async <T,>(action: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    try {
      return await action();
    } catch (e) {
      notify(e);
    } finally {
      setBusy(false);
    }
  };
  return { busy, run };
}
