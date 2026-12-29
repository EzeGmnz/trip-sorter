import type { Box } from "./api";
import type { Vector } from "./swipe";

type Size = { w: number; h: number };
type Photo = Size & { face: Box | null };
/** Where photos are shown. The controls float over it, and a whole photo sits in the room between them. */
export type Stage = Size & { room?: Size & { x: number; y: number } };
export type Insets = { top: number; right: number; bottom: number; left: number };

/** How a photo is shown: `z` 1 is all of it, and x and y move away from the subject as a share of the photo. */
export type View = { z: number; x: number; y: number };
export const WHOLE: View = { z: 1, x: 0, y: 0 };
/** Close on the subject. How close depends on the photo and the screen, so it's worked out when drawn. */
export const CLOSE: View = { z: 0, x: 0, y: 0 };
export const isZoomed = (view: View) => view.z !== 1;

export function stageOf({ w, h }: Size, insets?: Insets): Stage {
  if (!insets) return { w, h };
  const { top, right, bottom, left } = insets;
  return { w, h, room: { x: left, y: top, w: Math.max(1, w - left - right), h: Math.max(1, h - top - bottom) } };
}

const fitScale = (photo: Size, { room, ...stage }: Stage) => Math.min((room ?? stage).w / photo.w, (room ?? stage).h / photo.h) || 1;

/** Only a tall photo on a tall screen fills it. Filling with a wide one would leave most of the photo out. */
export const canFill = (photo: Size, stage: Size) => photo.h > photo.w && stage.h > stage.w;

/** Covers the stage, as close to the subject as the edges allow. */
export const filled = (photo: Photo, stage: Stage): View => ({ z: Math.max(1, Math.max(stage.w / photo.w, stage.h / photo.h) / fitScale(photo, stage)), x: 0, y: 0 });

const subject = ({ face }: Photo): Vector => (face ? { x: face[0] + face[2] / 2, y: face[1] + face[3] / 2 } : { x: 0.5, y: 0.5 });

/** Close enough to judge sharpness, but not past actual size. */
export function closeZoom(photo: Photo, stage: Stage) {
  const fitted = fitScale(photo, stage);
  const [, , w, h] = photo.face ?? [0, 0, 1, 1];
  const filled = 0.4 * Math.min(stage.w / (w * photo.w * fitted), stage.h / (h * photo.h * fitted));
  return Math.min(Math.max(filled, 3), 7, Math.max(1 / fitted, 1.5));
}

const zoomOf = (view: View, like: Photo, stage: Stage) => view.z || closeZoom(like, stage);

/** Where to draw the photo. `like` sets the scale, so compared shots are equally close. Never leaves a gap at an edge. */
export function place(photo: Photo, stage: Stage, view: View, like: Photo = photo) {
  const scale = zoomOf(view, like, stage) * fitScale(like, stage);
  const [w, h] = [photo.w * scale, photo.h * scale];
  const center = subject(photo);
  const { room = { ...stage, x: 0, y: 0 } } = stage;
  const along = (length: number, whole: number, at: number, start: number, free: number) => {
    if (length > whole) return Math.min(0, Math.max(whole - length, whole / 2 - at * length));
    // Moves from the middle of the free room to the middle of the stage as it grows out of the first.
    const grown = length <= free || free >= whole ? 0 : (length - free) / (whole - free);
    return (start + free / 2) * (1 - grown) + (whole / 2) * grown - length / 2;
  };
  return { w, h, x: along(w, stage.w, center.x + view.x, room.x, room.w), y: along(h, stage.h, center.y + view.y, room.y, room.h) };
}

/** The view that's really on screen, so dragging back from an edge responds at once. */
export function settle(photo: Photo, stage: Stage, view: View, like: Photo = photo): View {
  const at = place(photo, stage, view, like);
  const center = subject(photo);
  return { z: zoomOf(view, like, stage), x: (stage.w / 2 - at.x) / at.w - center.x, y: (stage.h / 2 - at.y) / at.h - center.y };
}

export function panBy(photo: Photo, stage: Stage, view: View, by: Vector, like: Photo = photo): View {
  const { w, h } = place(photo, stage, view, like);
  return settle(photo, stage, { ...view, x: view.x - by.x / w, y: view.y - by.y / h }, like);
}

/** Zooms by `ratio` while the point that was at `from` moves to `to`. */
export function zoomAt(photo: Photo, stage: Stage, view: View, from: Vector, to: Vector, ratio: number, like: Photo = photo): View {
  const before = settle(photo, stage, view, like);
  const at = place(photo, stage, before, like);
  const z = Math.min(Math.max(1, before.z * ratio), Math.max(1 / fitScale(like, stage), 3));
  const grown = z / before.z;
  const center = subject(photo);
  const held = { x: (from.x - at.x) / at.w, y: (from.y - at.y) / at.h };
  return settle(photo, stage, { z, x: held.x + (stage.w / 2 - to.x) / (at.w * grown) - center.x, y: held.y + (stage.h / 2 - to.y) / (at.h * grown) - center.y }, like);
}
