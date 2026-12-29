"use client";

import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { Choice, Item } from "@/lib/api";
import { tickOf } from "@/lib/color";
import { useSize } from "@/lib/hooks";
import { dayOf, decision } from "@/lib/media";
import styles from "./ContactStrip.module.css";

/** Height says what was chosen, because the color is the photo's own. */
const HEIGHTS: Record<Choice, number> = { share: 1, album: 0.72, maybe: 0.48, reject: 0.22 };
/** One that's still to sort. It's faint as well, so it can't pass for a choice. */
const TODO = { height: 0.36, alpha: 0.45 };

const DAY_GAP = 4;

/** Where each photo sits, leaving a small break between days. */
function layout(items: Item[], width: number) {
  const breaks = items.map((m, i) => i > 0 && dayOf(m) !== dayOf(items[i - 1]));
  const days = breaks.filter(Boolean).length;
  const gap = Math.min(DAY_GAP, width / 4 / Math.max(1, days));
  const step = (width - days * gap) / Math.max(1, items.length);
  let x = 0;
  return {
    step,
    at: breaks.map((starts) => {
      if (starts) x += gap;
      const here = x;
      x += step;
      return here;
    }),
  };
}

type Props = {
  items: Item[];
  me: number;
  currentId?: number;
  label?: string;
  className?: string;
  /** Goes to a place among the items, or on from there in one direction. */
  onJump?: (at: number, toward?: -1 | 1) => void;
  /** Where a finger is while it slides, or nothing once it lifts. */
  onAim?: (at?: number) => void;
};

/** Every photo as one tick in its own color, in the order they were taken. Together they look like the trip. */
export function ContactStrip({ items, me, currentId, label, className, onJump, onAim }: Props) {
  const [aim, setAim] = useState<number>();
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const marker = useRef<HTMLSpanElement>(null);
  const { w, h } = useSize(box);

  useEffect(() => {
    const pen = canvas.current?.getContext("2d");
    if (!canvas.current || !pen || !w) return;
    const sharpness = window.devicePixelRatio || 1;
    canvas.current.width = Math.round(w * sharpness);
    canvas.current.height = Math.round(h * sharpness);
    pen.scale(sharpness, sharpness);
    const { step, at } = layout(items, w);
    const width = step > 3 ? step - 1 : step;
    items.forEach((item, i) => {
      const choice = decision(item, me);
      const height = choice ? HEIGHTS[choice] : TODO.height;
      pen.globalAlpha = choice ? 1 : TODO.alpha;
      pen.fillStyle = tickOf(item.color);
      pen.fillRect(at[i], h * (1 - height), width, h * height);
    });
  }, [items, me, w, h]);

  useEffect(() => {
    if (!marker.current) return;
    const index = aim ?? items.findIndex((m) => m.id === currentId);
    const { step, at } = layout(items, w);
    marker.current.hidden = index < 0;
    if (index >= 0) marker.current.style.transform = `translateX(${at[index] + step / 2 - 1}px)`;
  }, [items, currentId, w, aim]);

  function point(at?: number) {
    setAim(at);
    onAim?.(at);
  }

  const under = (e: PointerEvent) => {
    const x = e.clientX - box.current!.getBoundingClientRect().x;
    return Math.max(
      0,
      layout(items, w).at.findLastIndex((start) => start <= x),
    );
  };

  function onKeyDown(e: KeyboardEvent) {
    const here = items.findIndex((m) => m.id === currentId);
    const day = (i: number) => dayOf(items[i]);
    const startOf = (i: number) => items.findIndex((m) => dayOf(m) === day(i));
    const go: Record<string, () => void> = {
      ArrowLeft: () => onJump!(here - 1, -1),
      ArrowRight: () => onJump!(here + 1, 1),
      Home: () => onJump!(0, 1),
      End: () => onJump!(items.length - 1, -1),
      PageDown: () => onJump!(items.findLastIndex((m) => dayOf(m) === day(here)) + 1, 1),
      PageUp: () => onJump!(startOf(startOf(here) < here ? here : Math.max(0, here - 1)), 1),
    };
    if (here < 0 || !go[e.key]) return;
    e.preventDefault();
    go[e.key]();
  }

  function onPointerDown(e: PointerEvent) {
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    point(under(e));
  }

  function onPointerUp(e: PointerEvent) {
    if (aim === undefined) return;
    point();
    onJump!(under(e));
  }

  if (!onJump)
    return (
      <div ref={box} className={`${styles.strip} ${className ?? ""}`} role={label ? "img" : undefined} aria-label={label} aria-hidden={!label || undefined}>
        <canvas ref={canvas} />
        {currentId !== undefined && <span ref={marker} className={styles.marker} hidden />}
      </div>
    );
  return (
    <div
      ref={box}
      className={`${styles.strip} ${className ?? ""}`}
      data-aiming={aim !== undefined || undefined}
      role="slider"
      tabIndex={0}
      aria-label="Place in the trip"
      aria-valuemin={1}
      aria-valuemax={items.length}
      aria-valuenow={items.findIndex((m) => m.id === currentId) + 1}
      aria-valuetext={label}
      // Keeps focus where it was, so the arrow keys go on choosing after a click here.
      onMouseDown={(e) => e.preventDefault()}
      onPointerDown={onPointerDown}
      onPointerMove={(e) => aim !== undefined && point(under(e))}
      onPointerUp={onPointerUp}
      onPointerCancel={() => point()}
      onKeyDown={onKeyDown}
    >
      <canvas ref={canvas} />
      <span ref={marker} className={styles.marker} hidden />
    </div>
  );
}
