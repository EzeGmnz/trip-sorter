import type { Item } from "./api";
import type { Vector } from "./swipe";

/** How much of a photo's longest side the loupe shows. The Mac cuts the same square out of the full-size photo. */
export const SPOT = 0.12;

type Size = { w: number; h: number };

/** Moves a spot, given as shares of the photo, inward until the whole square around it is in the photo. */
export function inside({ w, h }: Size, { x, y }: Vector): Vector {
  const side = SPOT * Math.max(w, h);
  const keep = (at: number, length: number) => (side >= length ? 0.5 : Math.min(1 - side / 2 / length, Math.max(side / 2 / length, at)));
  return { x: keep(x, w), y: keep(y, h) };
}

/** Where to draw the photo so the square around a spot fills a circle this wide. */
export function enlarged(photo: Size, spot: Vector, circle: number) {
  const scale = circle / (SPOT * Math.max(photo.w, photo.h));
  const at = inside(photo, spot);
  const [width, height] = [photo.w * scale, photo.h * scale];
  return { width, height, left: circle / 2 - at.x * width, top: circle / 2 - at.y * height };
}

/** The name of the full-size square on the Mac, in thousandths, so the same spot is only loaded once. */
export const spotName = (photo: Size, spot: Vector) => {
  const { x, y } = inside(photo, spot);
  return `spot-${Math.round(x * 1000)}-${Math.round(y * 1000)}` as const;
};

/** Starts on the subject, because that's what has to be sharp. */
export const subjectOf = ({ face }: Pick<Item, "face">): Vector => (face ? { x: face[0] + face[2] / 2, y: face[1] + face[3] / 2 } : { x: 0.5, y: 0.5 });

/** Where the loupe starts in a set. Loading that spot early has to ask for the same one. */
export const startOf = (items: Item[]) => inside(items[0], subjectOf(items[0]));
