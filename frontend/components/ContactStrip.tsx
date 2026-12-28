"use client";

import { useEffect, useRef } from "react";
import type { Choice, Item } from "@/lib/api";
import { useSize } from "@/lib/hooks";
import { dayOf, ownVote } from "@/lib/media";
import styles from "./ContactStrip.module.css";

/** Height as well as color tells the choices apart. */
const TICKS: Record<Choice | "todo", { color: string; height: number }> = {
  share: { color: "--share", height: 1 },
  album: { color: "--album", height: 0.7 },
  maybe: { color: "--maybe", height: 0.45 },
  reject: { color: "--reject", height: 0.25 },
  todo: { color: "--unsorted", height: 0.25 },
};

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

type Props = { items: Item[]; me: number; currentId?: number; label?: string; className?: string };

/** Every photo as one tick in the order they were taken, drawn on a single canvas. */
export function ContactStrip({ items, me, currentId, label, className }: Props) {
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
    const theme = getComputedStyle(canvas.current);
    const { step, at } = layout(items, w);
    const width = step > 3 ? step - 1 : step;
    for (const [choice, tick] of Object.entries(TICKS)) {
      pen.fillStyle = theme.getPropertyValue(tick.color);
      items.forEach((item, i) => {
        if ((ownVote(item, me) ?? "todo") === choice) pen.fillRect(at[i], h * (1 - tick.height), width, h * tick.height);
      });
    }
  }, [items, me, w, h]);

  useEffect(() => {
    if (!marker.current) return;
    const index = items.findIndex((m) => m.id === currentId);
    const { step, at } = layout(items, w);
    marker.current.hidden = index < 0;
    if (index >= 0) marker.current.style.transform = `translateX(${at[index] + step / 2 - 1}px)`;
  }, [items, currentId, w]);

  return (
    <div ref={box} className={`${styles.strip} ${className ?? ""}`} role={label ? "img" : undefined} aria-label={label} aria-hidden={!label || undefined}>
      <canvas ref={canvas} />
      {currentId !== undefined && <span ref={marker} className={styles.marker} hidden />}
    </div>
  );
}
