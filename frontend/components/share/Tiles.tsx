"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { reducedMotion } from "@/lib/motion";
import type { Size } from "@/lib/share";
import styles from "./share.module.css";

export type Tile = { key: string; label: string; picture: ReactNode; note?: string };
type Props = { label: string; tiles: Tile[]; shape: Size; onOpen: (at: number) => void; /** Without it the order can't change. */ onMove?: (from: number, to: number) => void };

/** Far enough with a mouse, or long enough with a finger, to be a drag and not a press or a scroll. */
const FAR = 6;
const LONG = 260;
/** This close to the top or bottom of the screen, it scrolls along. */
const EDGE = 90;

type Drag = { from: number; to: number; id: number; x: number; y: number; at: { x: number; y: number }; scrolled: number; spots: DOMRect[]; on: boolean; timer?: ReturnType<typeof setTimeout>; frame?: number };

/** Everything in order, to open or to drag to another place. While one is dragged only transforms change. */
export function Tiles({ label, tiles, shape, onOpen, onMove }: Props) {
  const list = useRef<HTMLUListElement>(null);
  const drag = useRef<Drag>(undefined);
  /** The press that ends a drag isn't one to open it. */
  const moved = useRef(false);

  const each = () => [...(list.current?.children ?? [])] as HTMLElement[];
  const clear = () => each().forEach((li) => (li.style.transform = li.style.transition = li.style.zIndex = ""));

  function draw() {
    const d = drag.current;
    if (!d?.on) return;
    const down = window.scrollY - d.scrolled;
    const [dx, dy] = [d.at.x - d.x, d.at.y - d.y + down];
    const own = d.spots[d.from];
    const [x, y] = [own.x + own.width / 2 + dx, own.y + own.height / 2 + dy];
    const far = d.spots.map((s) => Math.hypot(s.x + s.width / 2 - x, s.y + s.height / 2 - y));
    d.to = far.indexOf(Math.min(...far));
    each().forEach((li, i) => {
      if (i === d.from) return void (li.style.transform = `translate(${dx}px, ${dy}px) scale(1.04)`);
      const goes = i > d.from && i <= d.to ? i - 1 : i < d.from && i >= d.to ? i + 1 : i;
      li.style.transition = reducedMotion() ? "none" : "transform 160ms var(--ease)";
      li.style.transform = goes === i ? "" : `translate(${d.spots[goes].x - d.spots[i].x}px, ${d.spots[goes].y - d.spots[i].y}px)`;
    });
  }

  function scroll() {
    const d = drag.current;
    if (!d?.on) return;
    const over = Math.min(0, d.at.y - EDGE) + Math.max(0, d.at.y - (window.innerHeight - EDGE));
    if (over) {
      window.scrollBy(0, over / 6);
      draw();
    }
    d.frame = requestAnimationFrame(scroll);
  }

  function start() {
    const d = drag.current;
    if (!d) return;
    Object.assign(d, { on: true, scrolled: window.scrollY, spots: each().map((li) => li.getBoundingClientRect()) });
    each()[d.from].style.zIndex = "2";
    draw();
    scroll();
  }

  function end(keep: boolean) {
    const d = drag.current;
    if (!d) return;
    clearTimeout(d.timer);
    if (d.frame) cancelAnimationFrame(d.frame);
    drag.current = undefined;
    if (!d.on) return;
    moved.current = true;
    setTimeout(() => (moved.current = false));
    // The new order takes over in the same moment.
    if (keep && d.to !== d.from) onMove!(d.from, d.to);
    clear();
  }

  useEffect(() => {
    const element = list.current;
    // Once a finger holds a tile the page stays where it is. React's own listeners can't say so.
    const hold = (e: TouchEvent) => drag.current?.on && e.cancelable && e.preventDefault();
    const stop = (e: KeyboardEvent) => e.key === "Escape" && drag.current?.on && end(false);
    element?.addEventListener("touchmove", hold, { passive: false });
    window.addEventListener("keydown", stop);
    return () => {
      element?.removeEventListener("touchmove", hold);
      window.removeEventListener("keydown", stop);
      if (drag.current?.frame) cancelAnimationFrame(drag.current.frame);
      clearTimeout(drag.current?.timer);
    };
  });

  return (
    <ul ref={list} className={styles.tiles} aria-label={label} style={{ "--shape": `${shape[0]} / ${shape[1]}` } as React.CSSProperties}>
      {tiles.map((t, i) => (
        <li key={t.key}>
          <button
            data-testid="tile"
            aria-label={`${t.label}${t.note ? `. ${t.note}` : ""}`}
            onClick={() => !moved.current && onOpen(i)}
            onContextMenu={(e) => onMove && e.preventDefault()}
            onPointerDown={(e) => {
              if (!onMove || e.button || drag.current) return;
              const { pointerId: id, clientX: x, clientY: y, pointerType } = e;
              e.currentTarget.setPointerCapture(id);
              drag.current = { from: i, to: i, id, x, y, at: { x, y }, scrolled: 0, spots: [], on: false, timer: pointerType === "mouse" ? undefined : setTimeout(start, LONG) };
            }}
            onPointerMove={(e) => {
              const d = drag.current;
              if (!d || d.id !== e.pointerId) return;
              d.at = { x: e.clientX, y: e.clientY };
              if (d.on) return draw();
              if (Math.hypot(d.at.x - d.x, d.at.y - d.y) < FAR) return;
              if (e.pointerType === "mouse") start();
              else end(false);
            }}
            onPointerUp={(e) => drag.current?.id === e.pointerId && end(true)}
            onPointerCancel={(e) => drag.current?.id === e.pointerId && end(false)}
          >
            {t.picture}
            <span className={styles.number}>{i + 1}</span>
            {t.note && <span className={styles.note}>{t.note}</span>}
          </button>
        </li>
      ))}
    </ul>
  );
}
