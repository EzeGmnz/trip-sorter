import { useCallback, useState, type CSSProperties } from "react";
import type { Item } from "./api";
import { deviceStorage } from "./votes";

/** How high a row is, at least. Previews are 520 px, so larger ones would look soft. */
export const SIZES = [88, 128, 184, 250, 340];
const VIEW = "trip-sorter:grid";

type Tiles = { size?: number; square: boolean };

function read(text: string | null): Tiles {
  try {
    const { size, square } = JSON.parse(text ?? "{}");
    return { size: SIZES[size] ? size : undefined, square: square === true };
  } catch {
    return { square: false };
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
    square: tiles.square,
    style: { "--row": `${SIZES[size]}px` } as CSSProperties,
    resize: (by: number) => save({ ...tiles, size: Math.min(SIZES.length - 1, Math.max(0, size + by)) }),
    setSquare: (square: boolean) => save({ ...tiles, square }),
  };
}

/** How wide a photo's tile is for its height. A panorama gives a little, so it doesn't take a row for itself. */
export const shapeOf = ({ w, h, error }: Pick<Item, "w" | "h" | "error">) => (error || !w || !h ? 1 : Math.min(2.4, Math.max(0.5, w / h)));

export const ARROWS = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"];

export type Tile = { x: number; y: number; w: number };

/** The tile an arrow key leads to, from where each one is. Up and down go to the one in the next row whose middle is nearest. */
export function neighbor(tiles: Tile[], index: number, key: string): number {
  if (key === "ArrowLeft") return Math.max(0, index - 1);
  if (key === "ArrowRight") return Math.min(tiles.length - 1, index + 1);
  const by = key === "ArrowUp" ? -1 : 1;
  const here = tiles[index];
  // Tiles of one row can be a fraction of a pixel apart.
  const sameRow = (a: Tile, b: Tile) => Math.abs(a.y - b.y) < 2;
  let at = index;
  while (tiles[at] && sameRow(tiles[at], here)) at += by;
  const row = tiles[at];
  if (!row) return index;
  const middle = ({ x, w }: Tile) => x + w / 2;
  let best = at;
  for (; tiles[at] && sameRow(tiles[at], row); at += by) if (Math.abs(middle(tiles[at]) - middle(here)) < Math.abs(middle(tiles[best]) - middle(here))) best = at;
  return best;
}
