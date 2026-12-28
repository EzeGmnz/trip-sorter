"use client";

import { useParams } from "next/navigation";
import { useCallback, useEffect, useEffectEvent, useMemo, useRef, useState, useSyncExternalStore, type RefObject } from "react";
import { useSession, type Session } from "@/components/App";
import { api, type Choice, type MediaList, type Trip } from "./api";
import { byTime, withVote } from "./media";
import { Store } from "./store";

const trips = new Map<number, Store<Trip>>();
const lists = new Map<number, Store<MediaList>>();

const once = <T>(map: Map<number, Store<T>>, id: number, create: () => Store<T>) => {
  if (!map.has(id)) map.set(id, create());
  return map.get(id)!;
};

const tripStore = (id: number) => once(trips, id, () => new Store(() => api<Trip>(`trips/${id}`)));

export const mediaStore = (id: number, { me, owner, queue }: Session) =>
  once(lists, id, () => new Store(async () => {
    const since = Date.now();
    const list = await api<MediaList>(`trips/${id}/media`);
    const newer = queue.newerThan(since);
    const media = list.media.map((item) => (newer.has(item.id) ? withVote(item, me.id, newer.get(item.id)!, owner) : item));
    return { ...list, media: media.sort(byTime) };
  }));

export function eachList(action: (store: Store<MediaList>) => void) {
  lists.forEach(action);
}

export const useTripId = () => Number(useParams<{ id: string }>().id);

export function useStore<T>(store: Store<T>) {
  return useSyncExternalStore(store.subscribe, store.state, store.state);
}

export function useLoadWhenVisible(load: () => void) {
  useEffect(() => {
    const visible = () => {
      if (!document.hidden) load();
    };
    visible();
    document.addEventListener("visibilitychange", visible);
    return () => document.removeEventListener("visibilitychange", visible);
  }, [load]);
}

export const isActive = (job: { state: string }) => job.state === "queued" || job.state === "running";

export function useTrip(id: number) {
  const store = tripStore(id);
  const { data, error } = useStore(store);
  const busy = data?.jobs.some(isActive) ?? false;
  useLoadWhenVisible(store.load);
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

export function useMedia(id: number) {
  const session = useSession();
  const store = mediaStore(id, session);
  const { data, error } = useStore(store);
  useLoadWhenVisible(store.load);
  const { me, owner, queue } = session;
  const vote = useCallback(
    (itemId: number, choice: Choice | null) => {
      store.update((list) => ({ ...list, media: list.media.map((m) => (m.id === itemId ? withVote(m, me.id, choice, owner) : m)) }));
      queue.push(itemId, choice);
    },
    [store, me.id, owner, queue],
  );
  const byId = useMemo(() => new Map(data?.media.map((m) => [m.id, m])), [data]);
  return { items: data?.media, groups: data?.groups, byId, error, reload: store.load, update: store.update.bind(store), vote };
}

/** Loads the media again each time a task finishes. */
export function useReloadAfterJobs(trip: Trip | undefined, reload: () => void) {
  const finished = trip?.jobs.filter((j) => !isActive(j)).map((j) => j.id).join();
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
