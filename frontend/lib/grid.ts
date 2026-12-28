import { useCallback, useState, type CSSProperties } from "react";
import { deviceStorage } from "./votes";

/** The least width of a tile. Previews are 520 px, so larger ones would look soft. */
export const SIZES = [80, 112, 160, 220, 300];
const VIEW = "trip-sorter:grid";

type Tiles = { size?: number; whole: boolean };

function read(text: string | null): Tiles {
  try {
    const { size, whole } = JSON.parse(text ?? "{}");
    return { size: SIZES[size] ? size : undefined, whole: whole === true };
  } catch {
    return { whole: false };
  }
}

/** How the grid looks, remembered on this device. */
export function useTiles() {
  const [storage] = useState(() => deviceStorage());
  const [tiles, setTiles] = useState(() => read(storage.get(VIEW)));
  const size = tiles.size ?? (typeof window !== "undefined" && window.innerWidth >= 900 ? 2 : 1);
  const save = useCallback(
    (next: Tiles) => {
      storage.set(VIEW, JSON.stringify(next));
      setTiles(next);
    },
    [storage],
  );
  return {
    size,
    whole: tiles.whole,
    style: { "--tile": `${SIZES[size]}px` } as CSSProperties,
    resize: (by: number) => save({ ...tiles, size: Math.min(SIZES.length - 1, Math.max(0, size + by)) }),
    toggleWhole: () => save({ ...tiles, whole: !tiles.whole }),
  };
}

export const ARROWS = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"];

/**
 * The tile an arrow key leads to. Each day starts a new row, so moving up or down keeps the column
 * and stops at the last tile of a shorter row. `days` holds how many tiles each day has.
 */
export function neighbor(days: number[], index: number, key: string, columns: number): number {
  const total = days.reduce((a, b) => a + b, 0);
  if (key === "ArrowLeft") return Math.max(0, index - 1);
  if (key === "ArrowRight") return Math.min(total - 1, index + 1);
  let start = 0;
  let day = 0;
  while (index >= start + days[day]) start += days[day++];
  const place = index - start;
  const column = place % columns;
  if (key === "ArrowUp") {
    if (place >= columns) return index - columns;
    if (day === 0) return index;
    const above = days[day - 1];
    const lastRow = Math.floor((above - 1) / columns) * columns;
    return start - above + Math.min(above - 1, lastRow + column);
  }
  if (Math.floor(place / columns) < Math.floor((days[day] - 1) / columns)) return start + Math.min(days[day] - 1, place + columns);
  if (day === days.length - 1) return index;
  return start + days[day] + Math.min(days[day + 1] - 1, column);
}
