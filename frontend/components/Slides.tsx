"use client";

import { animate, motion, useMotionValue, type ValueAnimationTransition } from "motion/react";
import { useLayoutEffect, useRef, type PointerEvent } from "react";
import { fileUrl, type Item } from "@/lib/api";
import { GLIDE, reducedMotion } from "@/lib/motion";
import { poster } from "@/lib/picture";
import { reach, type Vector } from "@/lib/swipe";
import { useLiveView, type LiveView } from "@/lib/view";
import { Shot, toggleZoom } from "./Photo";
import styles from "./Slides.module.css";

/** Between two photos, so they don't look like one while they move. */
const GAP = 16;
const FLICK = { distance: 24, speed: 0.3 };

type Props = { item: Item; name: string; before?: Item; after?: Item; view: LiveView; onStep: (by: 1 | -1) => void };

/** An open photo, with the ones before and after it at its sides. They follow a finger, and slide over when another one opens. */
export function Slides({ item, name, before, after, view, onStep }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const x = useMotionValue(0);
  // The ones at the sides never show zoomed.
  const still = useLiveView();
  const held = useRef<number>(undefined);
  const speed = useRef(0);
  const start = useRef<Vector>(undefined);
  const was = useRef({ id: item.id, before: before?.id, after: after?.id });

  const settle = () => {
    if (reducedMotion()) x.jump(0);
    else animate(x, 0, { ...GLIDE, velocity: speed.current * 1000 } as ValueAnimationTransition);
    speed.current = 0;
  };

  useLayoutEffect(() => {
    const last = was.current;
    was.current = { id: item.id, before: before?.id, after: after?.id };
    if (last.id === item.id) return;
    const by = item.id === last.after ? 1 : item.id === last.before ? -1 : 0;
    const width = frame.current!.offsetWidth + GAP;
    // What's on screen stays where it is, also halfway through the last move, and goes on from there.
    x.jump(by && Math.max(-width, Math.min(width, x.get() + by * width)));
    settle();
  });

  const step = (by: 1 | -1) => ((by > 0 ? after : before) ? onStep(by) : settle());
  const swipe = {
    move: (by: Vector) => {
      if (held.current === undefined) {
        x.stop();
        held.current = x.get();
      }
      const to = held.current + by.x;
      // At either end it gives way only a little.
      x.set((to < 0 ? after : before) ? to : to / 3);
    },
    end: (by: Vector, { x: pace }: Vector) => {
      held.current = undefined;
      speed.current = pace;
      const forward = pace * Math.sign(by.x);
      const far = Math.abs(by.x) >= reach(frame.current!.offsetWidth) && forward > -FLICK.speed;
      const flicked = Math.abs(by.x) >= FLICK.distance && forward >= FLICK.speed;
      if (Math.abs(by.x) > Math.abs(by.y) && (far || flicked)) step(by.x < 0 ? 1 : -1);
      else settle();
    },
    cancel: () => {
      held.current = undefined;
      settle();
    },
  };

  /** A video has its own controls, so it only moves once the finger is up. */
  function lift(e: PointerEvent) {
    const from = start.current;
    start.current = undefined;
    const by = from && { x: e.clientX - from.x, y: e.clientY - from.y };
    if (by && Math.abs(by.x) > 40 && Math.abs(by.x) > 2 * Math.abs(by.y)) step(by.x < 0 ? 1 : -1);
  }

  return (
    <div ref={frame} className={styles.frame}>
      <motion.div className={styles.track} style={{ x }} data-testid="slides">
        {[before, item, after].map((m, i) => {
          if (!m) return null;
          const open = i === 1;
          return (
            <div key={m.id} className={styles.slide} style={{ transform: open ? undefined : `translateX(calc(${i - 1} * (100% + ${GAP}px)))` }} inert={!open} aria-hidden={!open || undefined}>
              {m.error ? (
                <p className={styles.problem}>This file couldn&apos;t be opened. {m.error}</p>
              ) : m.kind === "video" && open ? (
                <div onPointerDown={(e) => (start.current = { x: e.clientX, y: e.clientY })} onPointerUp={lift}>
                  <video src={fileUrl(m, "play")} poster={poster(m)} aria-label={name} controls playsInline autoPlay muted loop />
                </div>
              ) : (
                <Shot item={m} view={open ? view : still} onTap={() => toggleZoom(view)} swipe={swipe} />
              )}
            </div>
          );
        })}
      </motion.div>
    </div>
  );
}
