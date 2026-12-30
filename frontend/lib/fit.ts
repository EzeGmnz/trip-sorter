import { useCallback, useState, useSyncExternalStore } from "react";
import { deviceStorage } from "./votes";

/** One of two ways to look at photos, remembered on this device. */
function useRemembered(key: string, usual: string, other: string) {
  const [storage] = useState(() => deviceStorage());
  const [on, setOn] = useState(() => storage.get(key) !== other);
  const toggle = useCallback(() => {
    storage.set(key, on ? other : usual);
    setOn(!on);
  }, [storage, key, usual, other, on]);
  return [on, toggle] as const;
}

/** Whether tall photos fill a phone's screen, or show whole. */
export const useFill = () => useRemembered("trip-sorter:fit", "fill", "whole");
/** Whether similar shots are compared with the loupe, or next to each other. */
export const useLoupe = () => useRemembered("trip-sorter:similar", "loupe", "pairs");

/** Whether Stories and feed shows the stories. Someone who comes back a day later goes on where they were. */
export const useOnStories = () => useRemembered("trip-sorter:share", "story", "feed");

const MAC = "(min-width: 900px) and (min-height: 561px)";
const ON_ITS_SIDE = "(orientation: landscape) and (min-width: 480px) and (max-height: 560px)";
const besideNow = () => (window.matchMedia(MAC).matches ? "mac" : window.matchMedia(ON_ITS_SIDE).matches ? "phone" : undefined);
const watch = (changed: () => void) => {
  const queries = [MAC, ON_ITS_SIDE].map((q) => window.matchMedia(q));
  queries.forEach((q) => q.addEventListener("change", changed));
  return () => queries.forEach((q) => q.removeEventListener("change", changed));
};

/** Where the controls stand beside the photo instead of below it: on a Mac, or on a phone on its side. The style sheets ask the same way. */
export const useBeside = () => useSyncExternalStore(watch, besideNow, () => undefined);
