import { useCallback, useLayoutEffect, useRef, useState, type CSSProperties, type RefObject } from "react";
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

/** The gap between photos, as in `grid.module.css`. */
const GAP = 3;
/** Rows are drawn and left out together in pieces of about this height. */
const PIECE = 480;

/** Some rows of photos: which ones are in them, and how high they are together. */
export type Piece = { from: number; to: number; height: number };

/**
 * Where the browser breaks rows of these shapes, in pieces of a few rows. So those far from the screen can be an empty space of the same height.
 * It counts in 64ths of a pixel, as browsers do. The last row isn't stretched.
 */
export function piecesOf(shapes: number[], width: number, row: number): Piece[] {
  const pieces: Piece[] = [];
  if (!width) return pieces;
  const widthOf = (shape: number) => Math.min(width, Math.floor(shape * row * 64) / 64);
  let piece: Piece = { from: 0, to: 0, height: 0 };
  for (let from = 0, to = 0; from < shapes.length; from = to) {
    let [used, shape] = [0, 0];
    for (; to < shapes.length; to++) {
      const more = widthOf(shapes[to]) + (to > from ? GAP : 0);
      if (to > from && used + more > width) break;
      used += more;
      shape += shapes[to];
    }
    // What fills up the last row is one more thing in it, if its gap still fits.
    const rest = to === shapes.length && used + GAP <= width;
    // A tall photo with a row for itself only grows by its share, because shapes that add up to less than 1 don't fill a row.
    const high = rest ? row + (width - used - GAP) / (1000 + shape) : shape < 1 ? row + (width - used) : (width - (to - from - 1) * GAP) / shape;
    piece = { from: piece.from, to, height: piece.height + (piece.to > piece.from ? GAP : 0) + high };
    if (piece.height >= PIECE || to === shapes.length) {
      pieces.push(piece);
      piece = { from: to, to, height: 0 };
    }
  }
  return pieces;
}

export const ARROWS = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"];

export type Tile = { x: number; y: number; w: number };

/** The tile an arrow key leads to, from where each one is. Up and down go to the one in the next row whose middle is nearest, or just on if that isn't drawn. */
export function neighbor(tiles: (Tile | undefined)[], index: number, key: string): number {
  if (key === "ArrowLeft") return Math.max(0, index - 1);
  if (key === "ArrowRight") return Math.min(tiles.length - 1, index + 1);
  const by = key === "ArrowUp" ? -1 : 1;
  const here = tiles[index];
  const next = Math.min(tiles.length - 1, Math.max(0, index + by));
  if (!here) return next;
  // Tiles of one row can be a fraction of a pixel apart.
  const sameRow = (a: Tile, b: Tile) => Math.abs(a.y - b.y) < 2;
  let at = index;
  for (let tile; (tile = tiles[at]) && sameRow(tile, here); ) at += by;
  const row = tiles[at];
  if (!row) return at < 0 || at >= tiles.length ? index : next;
  const middle = ({ x, w }: Tile) => x + w / 2;
  let best = at;
  for (let tile; (tile = tiles[at]) && sameRow(tile, row); at += by) if (Math.abs(middle(tile) - middle(here)) < Math.abs(middle(tiles[best]!) - middle(here))) best = at;
  return best;
}

/** Drawn this far above and below the screen, so a quick flick doesn't get to an empty place. */
const AROUND = "1200px 0px";
const told = new Map<Element, (near: boolean) => void>();
let watcher: IntersectionObserver | undefined;

/** Whether something is on the screen, or close to it. */
export function useNear<T extends Element>() {
  const ref = useRef<T>(null);
  const [near, setNear] = useState(false);
  // Before it's painted, so what's on the screen at first isn't empty for a moment.
  useLayoutEffect(() => {
    const element = ref.current!;
    const { top, bottom } = element.getBoundingClientRect();
    if (bottom > 0 && top < window.innerHeight) setNear(true);
    watcher ??= new IntersectionObserver((all) => all.forEach((e) => told.get(e.target)?.(e.isIntersecting)), { rootMargin: AROUND });
    told.set(element, setNear);
    watcher.observe(element);
    return () => {
      told.delete(element);
      watcher!.unobserve(element);
    };
  }, []);
  return [ref, near] as const;
}

/** How wide the first `inside` of a box is, also after it changes. */
export function useWidth(box: RefObject<HTMLElement | null>, inside: string, there: boolean) {
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    if (!there || !box.current) return;
    const measure = () => setWidth(box.current?.querySelector(inside)?.getBoundingClientRect().width ?? 0);
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(box.current);
    return () => watch.disconnect();
  }, [box, inside, there]);
  return width;
}
