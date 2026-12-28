import type { Choice } from "./api";

export type Vector = { x: number; y: number };

const FLICK_SPEED = 0.5;
const FLICK_DISTANCE = 24;
const CLEAR_DIRECTION = 1.2;

export const reach = (size: number) => Math.min(130, Math.max(64, size * 0.24));

/** Turns a drag into a choice, or null to spring back. Speed is in pixels per millisecond. */
export function decide(move: Vector, speed: Vector, stage: { w: number; h: number }): Choice | null {
  const [ax, ay] = [Math.abs(move.x), Math.abs(move.y)];
  // A diagonal could mean either choice, so it means neither.
  if (Math.max(ax, ay) < Math.min(ax, ay) * CLEAR_DIRECTION) return null;
  const sideways = ax > ay;
  const [distance, along, size] = sideways ? [move.x, speed.x, stage.w] : [move.y, speed.y, stage.h];
  const forward = along * Math.sign(distance);
  if (forward < -FLICK_SPEED) return null;
  const flicked = Math.abs(distance) >= FLICK_DISTANCE && forward >= FLICK_SPEED;
  if (!flicked && Math.abs(distance) < reach(size)) return null;
  if (sideways) return distance > 0 ? "album" : "reject";
  return distance > 0 ? "maybe" : "share";
}

export const EXIT: Record<Choice, Vector> = { album: { x: 1, y: 0 }, reject: { x: -1, y: 0 }, share: { x: 0, y: -1 }, maybe: { x: 0, y: 1 } };

export const KEYS: Record<string, Choice> = { ArrowRight: "album", ArrowLeft: "reject", ArrowUp: "share", ArrowDown: "maybe" };

type Sample = Vector & { t: number };

/** Speed over the last moments of a drag, so a pause before letting go counts as stopping. */
export function speedOf(samples: Sample[], now: number): Vector {
  const recent = samples.filter((s) => now - s.t < 90);
  if (recent.length < 2) return { x: 0, y: 0 };
  const [a, b] = [recent[0], recent[recent.length - 1]];
  const time = Math.max(8, now - a.t);
  return { x: (b.x - a.x) / time, y: (b.y - a.y) / time };
}
