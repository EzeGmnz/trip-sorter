"use client";

import { useParams, usePathname, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useEffectEvent, useLayoutEffect, useMemo, useReducer, useRef, useState, useSyncExternalStore, type RefObject } from "react";
import { useSession, type Session } from "@/components/App";
import { api, messageOf, type Choice, type Item, type PartsAnswer, type CollectionsAnswer, type SearchAnswer, type Trip, type Turned } from "./api";
import type { ClocksAnswer } from "./clock";
import { filterQuery, parseFilter, type Filter, type Matches } from "./filter";
import { EVERY, finger, LiveList } from "./live";
import { looksStore } from "./looks";
import { choosing, withChange, type Change, type Step } from "./media";
import { Store } from "./store";
import { useAway, useTaken } from "./taken";
import type { Tone } from "./tone";
import type { Trim } from "./trim";
import { settleSpin, spin } from "./turns";
import { hold, land } from "./focus";

const trips = new Map<number, Store<Trip>>();
const lists = new Map<number, LiveList>();

const once = <S>(map: Map<number, S>, id: number, create: () => S) => {
  if (!map.has(id)) map.set(id, create());
  return map.get(id)!;
};

const tripStore = (id: number) => once(trips, id, () => new Store(() => api<Trip>(`trips/${id}`)));

export const mediaStore = (id: number, session: Session) => once(lists, id, () => new LiveList(id, session));

/** Everything on screen again, after a while without the Mac. */
export function reloadAll() {
  for (const store of [...lists.values(), ...trips.values()]) void store.load();
}

/** Someone's name, from whichever trip has loaded. */
export function nameOf(person: number) {
  for (const store of trips.values()) for (const p of store.state().data?.people ?? []) if (p.id === person) return p.name;
  return "Someone else";
}

export function eachList(action: (store: LiveList) => void) {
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

/** Finding people and things runs beside everything else, so nothing waits for it. */
export const isQuiet = (job: { kind?: string }) => job.kind === "faces" || job.kind === "things";
export const isActive = (job: { state: string; kind?: string }) => !isQuiet(job) && ["queued", "running", "stopping"].includes(job.state);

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

export type Vote = { id: number; change: Change };

/** `hold` are the photos this person is on, which a split deck then keeps from others. */
export function useMedia(id: number, hold?: number[]) {
  const session = useSession();
  const store = mediaStore(id, session);
  const { data, error } = useStore(store);
  const holding = useRef(hold);
  useEffect(() => {
    holding.current = hold;
  });
  const ask = useCallback(() => store.ask(holding.current), [store]);
  useLoadWhenVisible(ask);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const again = () => {
      timer = setTimeout(async () => {
        const list = store.state().data;
        // Someone's own choice from another device would take the photo away. What others decide in a split deck never does.
        const wait = document.hidden || !list || (finger.down && list.mode === "everyone");
        if (!wait) await ask();
        again();
      }, EVERY);
    };
    again();
    return () => clearTimeout(timer);
  }, [store, ask]);
  // Someone who was just dealt photos says so at once.
  const holds = !!hold?.length;
  useEffect(() => {
    // Not ask(), because the one that let them be dealt may still be finishing.
    if (holds) void store.catchUp(holding.current);
  }, [holds, store]);
  const { me, owner, queue } = session;
  const kept = !!useTaken()?.trips[id]?.ready;
  const away = useAway();
  useEffect(() => {
    if (!kept || away || !data) return;
    const save = () => void import("./take").then(({ keep }) => keep(id, data, me));
    const timer = setTimeout(save, 1500);
    // Someone who puts the phone away right after sorting is just about to leave.
    const hidden = () => document.hidden && (clearTimeout(timer), save());
    document.addEventListener("visibilitychange", hidden);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", hidden);
    };
  }, [id, kept, away, data, me]);
  const changeAll = useCallback(
    (votes: Vote[]) => {
      const changes = new Map(votes.map((v) => [v.id, v.change]));
      store.update((list) => ({ ...list, media: list.media.map((m) => (changes.has(m.id) ? withChange(m, me.id, changes.get(m.id)!, owner) : m)) }));
      queue.pushAll(votes);
    },
    [store, me.id, owner, queue],
  );
  /** Chooses for photos on purpose, over whatever was decided. Returns what undoes it. */
  const chooseAll = useCallback(
    (votes: { item: Item; choice: Choice | null }[]): Step[] => {
      const made = votes.map(({ item, choice }) => choosing(item, me.id, choice, item.decided?.tag));
      changeAll(made.map(({ step, change }) => ({ id: step.id, change })));
      return made.map(({ step }) => step);
    },
    [changeAll, me.id],
  );
  const media = data?.media;
  const byId = useMemo(() => new Map(media?.map((m) => [m.id, m])), [media]);
  return { items: media, groups: data?.groups, split: data?.mode === "split", others: store.others, byId, error, reload: store.catchUp, changeAll, chooseAll };
}

const NONE: ReadonlySet<number> = new Set();
const AT_ONCE = 40;

/**
 * Turns photos. Each press shows at once, and they're saved one after another, so each one counts. `checking` names the filter while it shows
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
    (path: string, body: { turns: number; ids?: number[]; earlier?: boolean }) => {
      const { ids = [], turns } = body;
      const known = new Map(store.state().data?.media.map((m) => [m.id, m]));
      const shown = turns ? ids.flatMap((i) => known.get(i) ?? []).filter((m) => m.kind === "photo") : [];
      spin(shown, turns);
      const answered = (saved: boolean) =>
        settleSpin(
          shown.map((m) => m.id),
          turns,
          saved,
        );
      setWaiting((n) => n + 1);
      const sent = line.current.then(async () => {
        try {
          const { media } = await api<{ media: Turned[] }>(path, body, { timeout: 30000 });
          const changes = new Map(media.map((m) => [m.id, m]));
          store.update((list) => ({ ...list, media: list.media.map((m) => (changes.has(m.id) ? { ...m, ...changes.get(m.id) } : m)) }));
          answered(true);
          return media.length;
        } catch (e) {
          answered(false);
          notify(shown.length ? `${shown.length > 1 ? "Those turns weren't" : "That turn wasn't"} saved. ${messageOf(e)}` : e);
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

/** Changes the parts of a trip. The photos and the filters follow. */
export function useParts(id: number) {
  const store = mediaStore(id, useSession());
  const { busy, run } = useAction();
  const change = (action: "find" | "name" | "merge" | "remove" | "put" | "take", data: object = {}) =>
    run(async () => {
      const answer = await api<PartsAnswer>(`trips/${id}/parts`, { action, ...data });
      await Promise.all([tripStore(id).load(), store.catchUp()]);
      return answer;
    });
  return { change, busy };
}

/** Changes what the owner put together under a name. Answers which collection it was, or nothing when it didn't work. */
export function useCollections(id: number) {
  const store = mediaStore(id, useSession());
  const { busy, run } = useAction();
  const change = (action: "put" | "take" | "name" | "section" | "remove", data: object) =>
    run(async () => {
      const answer = await api<CollectionsAnswer>(`trips/${id}/collections`, { action, ...data });
      await Promise.all([tripStore(id).load(), store.catchUp()]);
      return answer;
    });
  return { change, busy };
}

/** Puts the clock of a camera right, or takes that off. The photos get their new times and order. */
export function useClocks(id: number) {
  const store = mediaStore(id, useSession());
  const { busy, run } = useAction();
  const change = (data: { photo: number; seconds: number | null; since?: string | null; until?: string | null }) =>
    run(async () => {
      const answer = await api<ClocksAnswer>(`trips/${id}/clocks`, data, { timeout: 120000 });
      await Promise.all([tripStore(id).load(), store.catchUp()]);
      return answer;
    });
  return { change, busy };
}

const NO_PLACES: ReadonlyMap<number, number> = new Map();

/** Asks the Mac which photos show what these words say. Nothing until it has answered. Only the owner's searches look further than names. */
export function useFound(id: number, words: string, ready?: number) {
  const { owner, notify } = useSession();
  const [answer, setAnswer] = useState<{ found: Matches; on: boolean; left: number }>();
  // Photos that are looked at meanwhile don't move the ones on screen. Asking again does.
  const [asked, again] = useReducer((n: number) => n + 1, 0);
  useEffect(() => {
    if (!words || !owner || ready === undefined) return;
    let current = true;
    const show = ({ ids, likely, on, left }: SearchAnswer) => current && setAnswer({ found: { words, places: new Map(ids.map((m, i) => [m, i])), likely }, on, left });
    api<SearchAnswer>(`trips/${id}/search`, { words }, { timeout: 30000 }).then(show, (e) => {
      show({ ids: [], likely: 0, on: true, left: 0 });
      if (current) notify(e);
    });
    return () => {
      current = false;
    };
  }, [id, words, owner, ready, asked, notify]);
  const none = useMemo(() => ({ found: { words, places: NO_PLACES, likely: 0 }, on: false, left: 0 }), [words]);
  const now = !owner ? none : answer?.found.words === words ? answer : undefined;
  return { found: words ? now?.found : undefined, on: now?.on ?? true, left: now?.left ?? 0, looking: !!words && !now, again };
}

/** Picks a look for the trip, or for some of its photos. Answers how many it couldn't go on. */
export function useLook(id: number) {
  const store = mediaStore(id, useSession());
  const { busy, run } = useAction();
  const choose = (data: { look: number | null; strength: number; ids?: number[]; follow?: boolean }) =>
    run(async () => {
      const answer = await api<{ left: number }>(`trips/${id}/look`, data);
      // Their order depends on how much each is used.
      await Promise.all([tripStore(id).load(), store.catchUp(), looksStore.load()]);
      return answer;
    });
  return { choose, busy };
}

type Query = { shown: string; seen: string; written: string[]; here: boolean };

/** Saves brightness, contrast and a curve for some photos, and a crop for one. */
export function useEdit(id: number) {
  const store = mediaStore(id, useSession());
  const { busy, run } = useAction();
  const edit = (data: { ids: number[]; tone?: Tone | null; trim?: Trim | null }) =>
    run(async () => {
      const answer = await api<{ left: number }>(`trips/${id}/adjust`, data, { timeout: 60000 });
      await store.catchUp();
      return answer;
    });
  return { edit, busy };
}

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
export function useFilter(path: string, usual: Filter) {
  const [query, write] = useQuery(path);
  const filter = useMemo(() => parseFilter(query, usual), [query, usual]);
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

/** What the browser's tab and a screen reader call this page. */
export function useTitle(title: string) {
  useLayoutEffect(() => {
    document.title = `${title} - Trip Sorter`;
  }, [title]);
  // A link takes the keyboard along to the new page. The browser only does that when it loads one itself.
  useLayoutEffect(() => land([...document.querySelectorAll<HTMLElement>("main h1")].find((h) => h.checkVisibility())), []);
}

/** Runs a request while showing that it's busy, and keeps its error to show nearby. */
export function useAction() {
  const { notify } = useSession();
  const [busy, setBusy] = useState(false);
  const run = async <T>(action: () => Promise<T>): Promise<T | undefined> => {
    const back = hold();
    setBusy(true);
    try {
      return await action();
    } catch (e) {
      notify(e);
    } finally {
      setBusy(false);
      back();
    }
  };
  return { busy, run };
}
