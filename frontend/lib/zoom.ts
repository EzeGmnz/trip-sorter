import type { Box } from "./api";
import type { Vector } from "./swipe";

type Size = { w: number; h: number };
type Photo = Size & { face: Box | null };

export function fit(photo: Size, stage: Size): Size {
  if (!photo.w || !photo.h) return { w: 0, h: 0 };
  const scale = Math.min(stage.w / photo.w, stage.h / photo.h);
  return { w: photo.w * scale, h: photo.h * scale };
}

/** Screen pixels per photo pixel: close enough to judge sharpness, never beyond actual size. */
export function zoomScale(photo: Photo, stage: Size) {
  const fitted = fit(photo, stage).w / photo.w;
  if (!Number.isFinite(fitted)) return 1;
  const [, , w, h] = photo.face ?? [0, 0, 1, 1];
  const subject = 0.4 * Math.min(stage.w / (w * photo.w), stage.h / (h * photo.h));
  return Math.min(Math.max(subject, fitted * 3), fitted * 7, Math.max(1, fitted * 1.5));
}

/** Where to draw the zoomed photo so its subject is in the middle, moved by `pan` and never past an edge. */
export function place(photo: Photo, stage: Size, scale: number, pan: Vector) {
  const size = { w: photo.w * scale, h: photo.h * scale };
  const [x, y, w, h] = photo.face ?? [0, 0, 1, 1];
  const along = (length: number, room: number, center: number, move: number) =>
    length <= room ? (room - length) / 2 : Math.min(0, Math.max(room - length, room / 2 - center * length + move));
  return { ...size, x: along(size.w, stage.w, x + w / 2, pan.x), y: along(size.h, stage.h, y + h / 2, pan.y) };
}

/** The part of `pan` that had an effect, so dragging back from an edge responds at once. */
export function usefulPan(photo: Photo, stage: Size, scale: number, pan: Vector): Vector {
  const [x, y, w, h] = photo.face ?? [0, 0, 1, 1];
  const at = place(photo, stage, scale, pan);
  return { x: at.x - stage.w / 2 + (x + w / 2) * at.w, y: at.y - stage.h / 2 + (y + h / 2) * at.h };
}
