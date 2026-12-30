import type { Box, Item } from "./api";
import type { Match } from "./match";
import type { Vector } from "./swipe";

/**
 * Where each picture goes in its frame on Instagram, the same way `backend/media/instagram.py` works it out for the files.
 * Both are tested with `backend/media/tests/crops.json`. Sizes only come from the Mac: here everything is a share of the frame.
 */
export type Where = "feed" | "story";
export type Size = [w: number, h: number];
type Edges = [left: number, top: number, right: number, bottom: number];
/** A part of the upright picture: its middle, as shares, and how much closer than the largest part that fits. */
export type Place = { x: number; y: number; z: number };
export type Crop = Place | { whole: true };
/** The size of each row or column of a layout, and of each photo in it, as shares. */
export type Lines = { bands: number[]; cells: number[][] };
export type Story = { photos: number[]; layout: string; lines: Lines | null; gap: boolean };
export type Layout = Lines & { key: string };
export type About = { /** Around every face, or what stands out. */ subject: Box | null; /** The color next to it when it shows whole. */ around: string };
export type Sizes = {
  feed: Size;
  story: Size;
  grid: Size;
  covered: { top: number; bottom: number };
  seconds: number;
  most: number;
  closest: number;
  space: number;
  space_color: string;
  least: number;
};
export type Share = {
  /** Everything there is to choose from, and whether the owner did. Without a choice all of it is in both. */
  shared: number[];
  chosen: Record<Where, boolean>;
  posts: number[][];
  stories: Story[];
  crops: Record<Where, Record<string, Crop>>;
  about: Record<string, About>;
  /** The picture that each place is matched to. Only the owner knows. */
  match: Record<Where, Match | null>;
  revision: number;
  sizes: Sizes;
  layouts: Layout[];
};
/** Someone else's choices would show, so this person has to finish choosing first. */
export type ShareAnswer = Share | { wait: true };

export const isWhole = (crop?: Crop): crop is { whole: true } => !!crop && "whole" in crop;
const clamp = (v: number, least: number, most: number) => Math.min(Math.max(v, least), most);
const to = (digits: number) => (v: number) => Math.round(v * 10 ** digits) / 10 ** digits;

const largest = ([w, h]: Size, [tw, th]: Size): Size => (w / h < tw / th ? [w, (w * th) / tw] : [(h * tw) / th, h]);

/** The part of a picture that a frame shows, in the picture's own pixels, and whether a face doesn't fit. */
export function cropPlace(size: Size, target: Size, subject: Box | null, crop?: Place): { box: Edges; cut: boolean } {
  const [width, height] = size;
  let [w, h] = largest(size, target);
  let [cx, cy] = [width / 2, height / 2];
  let [x0, y0, x1, y1] = [0, 0, 0, 0];
  if (subject) {
    [x0, y0, x1, y1] = [subject[0] * width, subject[1] * height, (subject[0] + subject[2]) * width, (subject[1] + subject[3]) * height];
    // Faces sit better a little above the middle.
    [cx, cy] = [(x0 + x1) / 2, (y0 + y1) / 2 + h * 0.08];
  }
  if (crop) [w, h, cx, cy] = [w / crop.z, h / crop.z, crop.x * width, crop.y * height];
  const left = clamp(cx - w / 2, 0, Math.max(0, width - w));
  const top = clamp(cy - h / 2, 0, Math.max(0, height - h));
  const cut = !!subject && (x0 < left - 1 || y0 < top - 1 || x1 > left + w + 1 || y1 > top + h + 1);
  return { box: [left, top, Math.min(left + w, width), Math.min(top + h, height)], cut };
}

/** Where the whole picture is drawn, as shares of its frame. What's outside 0 to 1 is cut off. */
export type Spot = { left: number; top: number; width: number; height: number };

export function spotOf(size: Size, target: Size, subject: Box | null, crop?: Crop): Spot & { cut: boolean } {
  if (isWhole(crop)) {
    const scale = Math.min(target[0] / size[0], target[1] / size[1]);
    const [width, height] = [(size[0] * scale) / target[0], (size[1] * scale) / target[1]];
    return { left: (1 - width) / 2, top: (1 - height) / 2, width, height, cut: false };
  }
  const { box, cut } = cropPlace(size, target, subject, crop);
  const [w, h] = [box[2] - box[0], box[3] - box[1]];
  return { left: -box[0] / w, top: -box[1] / h, width: size[0] / w, height: size[1] / h, cut };
}

/** Moves and zooms a picture, so what was at `from` in the frame gets to `to`. Both are shares of the frame. It never leaves a gap at an edge. */
export function moveCrop(size: Size, target: Size, subject: Box | null, crop: Crop | undefined, from: Vector, at: Vector, ratio: number, closest: number): Place {
  // Coming from all of it, the largest part that fits is the first step.
  const now = isWhole(crop) ? { x: 0.5, y: 0.5, z: 1 } : crop;
  const { box } = cropPlace(size, target, subject, now);
  const [w, h] = [box[2] - box[0], box[3] - box[1]];
  const z = clamp((now?.z ?? 1) * ratio, 1, closest);
  const [full, tall] = largest(size, target);
  const [nw, nh] = [full / z, tall / z];
  const left = clamp(box[0] + from.x * w - at.x * nw, 0, Math.max(0, size[0] - nw));
  const top = clamp(box[1] + from.y * h - at.y * nh, 0, Math.max(0, size[1] - nh));
  return { x: to(5)((left + nw / 2) / size[0]), y: to(5)((top + nh / 2) / size[1]), z: to(4)(z) };
}

// Layouts

export const countsOf = (layout: string) => layout.split("-").slice(1).map(Number);
export const holds = (layout: string) => countsOf(layout).reduce((sum, n) => sum + n, 0);

function cuts(shares: number[], length: number, space: number): [number, number][] {
  const free = length - space * (shares.length - 1);
  let at = 0;
  return shares.map((share, n) => {
    const start = Math.floor(free * at + 0.5) + n * space;
    at += share;
    return [start, Math.floor(free * at + 0.5) + n * space];
  });
}

/** Where each photo of a layout goes in a frame of this size, one row or column after another. */
export function framesOf(layout: string, size: Size, lines: Lines, gap: boolean, space: number): Edges[] {
  const rows = layout.startsWith("rows");
  const between = gap ? Math.floor(size[0] * space + 0.5) : 0;
  const [along, across] = rows ? [size[1], size[0]] : size;
  return cuts(lines.bands, along, between).flatMap(([start, stop], n) => cuts(lines.cells[n], across, between).map(([a, b]): Edges => (rows ? [a, start, b, stop] : [start, a, stop, b])));
}

/** A line that can be dragged: between two bands, or between two photos of one band. Where it is, as shares of the frame. */
export type Line = { band: number | null; at: number; upright: boolean; x: number; y: number; length: number };

export function linesOf(layout: string, lines: Lines): Line[] {
  const rows = layout.startsWith("rows");
  const ends = (shares: number[]) => shares.reduce<number[]>((sums, v) => [...sums, (sums.at(-1) ?? 0) + v], []);
  const bands = ends(lines.bands);
  return [
    ...bands.slice(0, -1).map((v, at) => ({ band: null, at, upright: !rows, x: rows ? 0 : v, y: rows ? v : 0, length: 1 })),
    ...lines.cells.flatMap((cells, band) => {
      const start = band ? bands[band - 1] : 0;
      return ends(cells)
        .slice(0, -1)
        .map((v, at) => ({ band, at, upright: rows, x: rows ? v : start, y: rows ? start : v, length: lines.bands[band] }));
    }),
  ];
}

/** Moves a line by a share of the frame. The two sides of it keep their size together, and neither gets too small. */
export function moveLine(lines: Lines, { band, at }: Pick<Line, "band" | "at">, by: number, least: number): Lines {
  const shift = (shares: number[]) => {
    const both = shares[at] + shares[at + 1];
    const first = to(4)(clamp(shares[at] + by, least, both - least));
    return shares.map((v, i) => (i === at ? first : i === at + 1 ? to(4)(both - first) : v));
  };
  return band === null ? { ...lines, bands: shift(lines.bands) } : { ...lines, cells: lines.cells.map((c, i) => (i === band ? shift(c) : c)) };
}

/** What the arranging needs to know of a photo. */
export type Shot = { id: number; size: Size; subject: Box | null };
type Known = Pick<Share, "layouts" | "sizes">;

/** How much of a picture its frame leaves out, from 0 to 1. One that cuts a face counts as losing all of it. */
export function lost({ size, subject }: Shot, target: Size) {
  const [w, h] = largest(size, target);
  return cropPlace(size, target, subject).cut ? 1 : 1 - (w * h) / (size[0] * size[1]);
}

const average = (values: number[]) => values.reduce((sum, v) => sum + v, 0) / values.length;
const linesFor = ({ bands, cells }: Layout): Lines => ({ bands, cells });

/** The layouts for these photos, the one that leaves the least out first. */
export function fitting(shots: Shot[], { layouts, sizes }: Known) {
  return layouts
    .filter((l) => holds(l.key) === shots.length)
    .map((l) => ({ ...l, lost: average(framesOf(l.key, sizes.story, l, true, sizes.space).map(([left, top, right, bottom], i) => lost(shots[i], [right - left, bottom - top]))) }))
    .sort((a, b) => a.lost - b.lost);
}

const single = (id: number): Story => ({ photos: [id], layout: "", lines: null, gap: true });

/** Photos as one story, in the layout that suits them. Five don't fit in any, so the last one stays on its own. */
export function asStories(shots: Shot[], known: Known, gap = true): Story[] {
  if (shots.length < 2) return shots.map((s) => single(s.id));
  const [best] = fitting(shots, known);
  if (!best) return [...asStories(shots.slice(0, -1), known, gap), single(shots.at(-1)!.id)];
  return [{ photos: shots.map((s) => s.id), layout: best.key, lines: linesFor(best), gap }];
}

/** Puts photos together in one story, where the first of them was. The stories they leave get a layout for what's left. */
export function joinStories(stories: Story[], ids: number[], shotOf: (id: number) => Shot, known: Known): Story[] {
  const gap = stories.find((s) => s.layout && s.photos.some((i) => ids.includes(i)))?.gap ?? true;
  let placed = false;
  return stories.flatMap((story) => {
    const rest = story.photos.filter((i) => !ids.includes(i));
    if (rest.length === story.photos.length) return [story];
    const joined = placed ? [] : asStories(ids.map(shotOf), known, gap);
    placed = true;
    return [...joined, ...asStories(rest.map(shotOf), known, story.gap)];
  });
}

/** The same for posts, which just hold what's in them in order. */
export function joinPosts(posts: number[][], ids: number[]): number[][] {
  let placed = false;
  return posts.flatMap((post) => {
    const rest = post.filter((i) => !ids.includes(i));
    if (rest.length === post.length) return [post];
    const joined = placed ? [] : [ids];
    placed = true;
    return [...joined, ...(rest.length ? [rest] : [])];
  });
}

/** Takes one out of its story, to one of its own right after it. */
export const leaveStory = (stories: Story[], id: number, shotOf: (id: number) => Shot, known: Known): Story[] =>
  stories.flatMap((s) => (s.photos.includes(id) && s.photos.length > 1 ? [...asStories(s.photos.filter((i) => i !== id).map(shotOf), known, s.gap), single(id)] : [s]));

export const leavePost = (posts: number[][], id: number): number[][] => posts.flatMap((p) => (p.includes(id) && p.length > 1 ? [p.filter((i) => i !== id), [id]] : [p]));

export function moved<T>(list: T[], from: number, at: number): T[] {
  const rest = list.filter((_, i) => i !== from);
  return [...rest.slice(0, at), list[from], ...rest.slice(at)];
}

export const swapped = (ids: number[], a: number, b: number) => ids.map((i) => (i === a ? b : i === b ? a : i));

// Suggestions

/** Photos of one moment are at most this far apart, in minutes. */
const MOMENT = 30;
/** How much less has to be left out before it's worth suggesting. */
const BETTER = 0.2;

const minutes = (item: Item) => Date.parse(`${item.taken}Z`) / 6e4;
const belong = (a: Item, b: Item) => {
  if (!a.taken || !b.taken) return false;
  if (a.part !== b.part) return false;
  const apart = Math.abs(minutes(a) - minutes(b));
  return apart <= MOMENT || (a.part !== null && a.taken.slice(0, 10) === b.taken.slice(0, 10));
};

export type Suggestion = { ids: number[]; story: Story };

/** Photos next to each other that belong together and lose clearly less in one story than on their own. The owner decides. */
export function suggestions(stories: Story[], itemOf: (id: number) => Item | undefined, shotOf: (id: number) => Shot, known: Known): Suggestion[] {
  const out: Suggestion[] = [];
  const at = (n: number) => {
    const item = stories[n]?.photos.length === 1 ? itemOf(stories[n].photos[0]) : undefined;
    return item?.kind === "photo" ? item : undefined;
  };
  for (let n = 0; n < stories.length; ) {
    const run = [at(n)];
    while (run[0] && run.length < 3 && at(n + run.length) && belong(run.at(-1)!, at(n + run.length)!)) run.push(at(n + run.length));
    const found = [3, 2]
      .filter((k) => k <= run.length)
      .map((k) => run.slice(0, k).map((m) => shotOf(m!.id)))
      .map((shots) => ({ shots, better: average(shots.map((s) => lost(s, known.sizes.story))) - fitting(shots, known)[0].lost }))
      .sort((a, b) => b.better - a.better)[0];
    if (found?.better >= BETTER) out.push({ ids: found.shots.map((s) => s.id), story: asStories(found.shots, known)[0] });
    n += found?.better >= BETTER ? found.shots.length : 1;
  }
  return out;
}
