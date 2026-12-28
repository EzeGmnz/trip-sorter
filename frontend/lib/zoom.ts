import type { Box } from "./api";
import type { Vector } from "./swipe";

type Size = { w: number; h: number };
type Photo = Size & { face: Box | null };

/** How a photo is shown: `z` 1 is all of it, and x and y move away from the subject as a share of the photo. */
export type View = { z: number; x: number; y: number };
export const WHOLE: View = { z: 1, x: 0, y: 0 };
/** Close on the subject. How close depends on the photo and the screen, so it's worked out when drawn. */
export const CLOSE: View = { z: 0, x: 0, y: 0 };
export const isZoomed = (view: View) => view.z !== 1;

const fitScale = (photo: Size, stage: Size) => Math.min(stage.w / photo.w, stage.h / photo.h) || 1;

const subject = ({ face }: Photo): Vector => (face ? { x: face[0] + face[2] / 2, y: face[1] + face[3] / 2 } : { x: 0.5, y: 0.5 });

/** Close enough to judge sharpness, but not past actual size. */
export function closeZoom(photo: Photo, stage: Size) {
  const fitted = fitScale(photo, stage);
  const [, , w, h] = photo.face ?? [0, 0, 1, 1];
  const filled = 0.4 * Math.min(stage.w / (w * photo.w * fitted), stage.h / (h * photo.h * fitted));
  return Math.min(Math.max(filled, 3), 7, Math.max(1 / fitted, 1.5));
}

const zoomOf = (view: View, like: Photo, stage: Size) => view.z || closeZoom(like, stage);

/** Where to draw the photo. `like` sets the scale, so compared shots are equally close. Never leaves a gap at an edge. */
export function place(photo: Photo, stage: Size, view: View, like: Photo = photo) {
  const scale = zoomOf(view, like, stage) * fitScale(like, stage);
  const [w, h] = [photo.w * scale, photo.h * scale];
  const center = subject(photo);
  const along = (length: number, room: number, at: number) => (length <= room ? (room - length) / 2 : Math.min(0, Math.max(room - length, room / 2 - at * length)));
  return { w, h, x: along(w, stage.w, center.x + view.x), y: along(h, stage.h, center.y + view.y) };
}

/** The view that's really on screen, so dragging back from an edge responds at once. */
export function settle(photo: Photo, stage: Size, view: View, like: Photo = photo): View {
  const at = place(photo, stage, view, like);
  const center = subject(photo);
  return { z: zoomOf(view, like, stage), x: (stage.w / 2 - at.x) / at.w - center.x, y: (stage.h / 2 - at.y) / at.h - center.y };
}

export function panBy(photo: Photo, stage: Size, view: View, by: Vector, like: Photo = photo): View {
  const { w, h } = place(photo, stage, view, like);
  return settle(photo, stage, { ...view, x: view.x - by.x / w, y: view.y - by.y / h }, like);
}

/** Zooms by `ratio` while the point that was at `from` moves to `to`. */
export function zoomAt(photo: Photo, stage: Size, view: View, from: Vector, to: Vector, ratio: number, like: Photo = photo): View {
  const before = settle(photo, stage, view, like);
  const at = place(photo, stage, before, like);
  const z = Math.min(Math.max(1, before.z * ratio), Math.max(1 / fitScale(like, stage), 3));
  const grown = z / before.z;
  const center = subject(photo);
  const held = { x: (from.x - at.x) / at.w, y: (from.y - at.y) / at.h };
  return settle(photo, stage, { z, x: held.x + (stage.w / 2 - to.x) / (at.w * grown) - center.x, y: held.y + (stage.h / 2 - to.y) / (at.h * grown) - center.y }, like);
}
