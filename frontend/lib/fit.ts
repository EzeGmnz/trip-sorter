import { useCallback, useState } from "react";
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
