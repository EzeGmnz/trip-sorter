/** Cropping and straightening. The same numbers as in `media/trim.py`, and `tests/trims.json` checks that both agree. */

/** Left, top, width and height, as shares of the photo the way it stands. */
export type Box = [number, number, number, number];
export type Size = [number, number];
export type Trim = { /** Degrees to the right, around the middle. */ angle: number; box: Box };

export const STEEPEST = 20;
const LEAST = 0.1;
export const ALL: Box = [0, 0, 1, 1];

const round = (v: number, digits = 5) => Math.round(v * 10 ** digits) / 10 ** digits + 0;

/** How much of its size a box can keep around its middle without an empty corner. More than 1 when there's room left. */
function room([left, top, width, height]: Box, angle: number, [w, h]: Size) {
  const [cos, sin] = [Math.cos((angle * Math.PI) / 180), Math.sin((angle * Math.PI) / 180)];
  const [x, y] = [(left + width / 2 - 0.5) * w, (top + height / 2 - 0.5) * h];
  const [cx, cy] = [x * cos + y * sin, y * cos - x * sin];
  const a = Math.abs(((width * w) / 2) * cos) + Math.abs(((height * h) / 2) * sin);
  const b = Math.abs(((width * w) / 2) * sin) + Math.abs(((height * h) / 2) * cos);
  return Math.min((w / 2 - Math.abs(cx)) / a, (h / 2 - Math.abs(cy)) / b);
}

/** The same box, smaller around its middle if a corner would be outside the photo turned this far. */
export function fitted(box: Box, angle: number, size: Size): Box {
  const share = Math.min(1, room(box, angle, size));
  const [left, top, width, height] = box;
  if (share <= 0.02) return fitted([0.5 - width / 2, 0.5 - height / 2, width, height], angle, size);
  const [w, h] = [width * share, height * share];
  return [left + width / 2 - w / 2, top + height / 2 - h / 2, w, h].map((v) => round(v)) as Box;
}

const fits = (box: Box, angle: number, size: Size) =>
  box[0] >= -1e-6 && box[1] >= -1e-6 && box[0] + box[2] <= 1 + 1e-6 && box[1] + box[3] <= 1 + 1e-6 && Math.min(box[2], box[3]) >= LEAST - 1e-6 && room(box, angle, size) >= 1 - 1e-4;

/** As far from one box to another as there's photo. Both ends of the way are boxes that can be used, so everything in between is too. */
function towards(from: Box, to: Box, angle: number, size: Size): Box {
  if (fits(to, angle, size)) return to;
  let [good, bad] = [0, 1];
  const at = (t: number) => from.map((v, i) => v + (to[i] - v) * t) as Box;
  for (let i = 0; i < 14; i++) {
    const middle = (good + bad) / 2;
    if (fits(at(middle), angle, size)) good = middle;
    else bad = middle;
  }
  return good ? at(good) : from;
}

/** Moved by shares of the photo. Along an edge it slides on. */
export function moved(box: Box, x: number, y: number, angle: number, size: Size): Box {
  const across = towards(box, [box[0] + x, box[1], box[2], box[3]], angle, size);
  return towards(across, [across[0], box[1] + y, box[2], box[3]], angle, size);
}

export type Corner = "nw" | "ne" | "sw" | "se";
export const CORNERS: Corner[] = ["nw", "ne", "sw", "se"];

/** One corner moved by shares of the photo while the opposite one stays. `ratio` is width by height in pixels, or nothing when it's free. */
export function resized(box: Box, corner: Corner, x: number, y: number, ratio: number | undefined, angle: number, size: Size): Box {
  const [west, north] = [corner.endsWith("w"), corner.startsWith("n")];
  let width = Math.max(LEAST, box[2] + (west ? -x : x));
  let height = Math.max(LEAST, box[3] + (north ? -y : y));
  if (ratio) {
    const shares = (ratio * size[1]) / size[0];
    // Whichever way the finger went further decides.
    if (Math.abs(width - box[2]) * size[0] >= Math.abs(height - box[3]) * size[1]) height = width / shares;
    else width = height * shares;
    const least = LEAST / Math.min(width, height);
    if (least > 1) [width, height] = [width * least, height * least];
  }
  return towards(box, [west ? box[0] + box[2] - width : box[0], north ? box[1] + box[3] - height : box[1], width, height], angle, size);
}

/** The largest box of a shape around the middle of the one there is. */
export function shaped(box: Box, ratio: number, angle: number, size: Size): Box {
  const shares = (ratio * size[1]) / size[0];
  const [width, height] = shares > 1 ? [1, 1 / shares] : [shares, 1];
  const at = (start: number, old: number, now: number) => Math.min(1 - now, Math.max(0, start + old / 2 - now / 2));
  return fitted([at(box[0], box[2], width), at(box[1], box[3], height), width, height], angle, size);
}

/** What to save: nothing when all of the photo stays. */
export const asTrim = (angle: number, box: Box): Trim | null => (!angle && Math.min(box[2], box[3]) > 0.999 ? null : { angle, box: box.map((v) => Math.min(1, Math.max(0, round(v)))) as Box });
export const sameTrim = (a: Trim | null | undefined, b: Trim | null | undefined) => (!a || !b ? !a === !b : a.angle === b.angle && a.box.every((v, i) => Math.abs(v - b.box[i]) < 1e-4));

/** How large all of a photo is, from what's left of it. */
export const wholeSize = (w: number, h: number, trim: Trim | null | undefined): Size => (trim ? [Math.round(w / trim.box[2]), Math.round(h / trim.box[3])] : [w, h]);
