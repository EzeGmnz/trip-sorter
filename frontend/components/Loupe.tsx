"use client";

import { motion, useMotionValue, useTransform, type MotionValue } from "motion/react";
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { fileUrl, type Item } from "@/lib/api";
import { land } from "@/lib/focus";
import { number } from "@/lib/format";
import { useSize } from "@/lib/hooks";
import { enlarged, inside, spotName, startOf } from "@/lib/loupe";
import { pictureOf } from "@/lib/picture";
import type { Vector } from "@/lib/swipe";
import { place, WHOLE } from "@/lib/zoom";
import { Ground } from "./Ground";
import { pressed } from "./ChoiceBar";
import { BackIcon, CheckIcon, NextIcon } from "./Icons";
import { ItemPicture } from "./Photo";
import { TurnButtons } from "./TurnButtons";
import { IconButton } from "./ui";
import styles from "./Loupe.module.css";

/** How long the loupe has to rest before the full-size spots are asked for. */
const REST = 180;
const STEP = 0.02;

type Spot = { x: MotionValue<number>; y: MotionValue<number> };

/** One spot of a photo, enlarged. It moves with the finger using the preview, then the same spot at full size takes over. */
function Round({ item, spot, rested, size }: { item: Item; spot: Spot; rested?: Vector; size: number }) {
  const at = useTransform(() => enlarged(item, { x: spot.x.get(), y: spot.y.get() }, size));
  const x = useTransform(() => at.get().left);
  const y = useTransform(() => at.get().top);
  const { width, height } = enlarged(item, { x: 0.5, y: 0.5 }, size);
  const src = rested && fileUrl(item, spotName(item, rested));
  const [loaded, setLoaded] = useState<string>();
  return (
    <span className={styles.round} style={{ width: size, height: size }}>
      <motion.img {...pictureOf(item)} alt="" draggable={false} style={{ x, y, width, height }} />
      {src && (
        // eslint-disable-next-line @next/next/no-img-element
        <img key={src} src={src} alt="" draggable={false} className={styles.sharp} data-ready={loaded === src || undefined} onLoad={() => setLoaded(src)} />
      )}
    </span>
  );
}

type Props = {
  items: Item[];
  /** Shots that stay if this is confirmed. */
  keep: number[];
  /** The shot that shows large. */
  open: Item;
  onOpen: (item: Item) => void;
  onKeep: (item: Item) => void;
  onTurn: (item: Item, turns: 1 | 3) => void;
  isLocked: (item: Item) => boolean;
  note: (item: Item) => string | undefined;
};

/** The same spot of every similar shot, side by side and enlarged. Moving the loupe on one moves it on all of them. */
export function Loupe({ items, keep, open, onOpen, onKeep, onTurn, isLocked, note }: Props) {
  const stage = useRef<HTMLDivElement>(null);
  const room = useSize(stage);
  const wide = room.w >= 560;
  const [start] = useState(() => startOf(items));
  const spot: Spot = { x: useMotionValue(start.x), y: useMotionValue(start.y) };
  const [rested, setRested] = useState<Vector | undefined>(start);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  const at = place(open, room, WHOLE);
  const x = useTransform(() => at.x + inside(open, { x: spot.x.get(), y: 0.5 }).x * at.w);
  const y = useTransform(() => at.y + inside(open, { x: 0.5, y: spot.y.get() }).y * at.h);

  function move(to: Vector) {
    const next = inside(open, to);
    spot.x.set(next.x);
    spot.y.set(next.y);
    if (rested) setRested(undefined);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setRested(next), REST);
  }

  function follow(e: PointerEvent) {
    const box = stage.current!.getBoundingClientRect();
    move({ x: (e.clientX - box.x - at.x) / at.w, y: (e.clientY - box.y - at.y) / at.h });
  }

  function onKeyDown(e: KeyboardEvent) {
    const by = { ArrowLeft: [-STEP, 0], ArrowRight: [STEP, 0], ArrowUp: [0, -STEP], ArrowDown: [0, STEP] }[e.key];
    if (!by) return;
    // Elsewhere on the page the arrows change sets.
    e.preventDefault();
    move({ x: spot.x.get() + by[0], y: spot.y.get() + by[1] });
  }

  const index = items.indexOf(open);
  // At either end, the button that got there can't be pressed anymore.
  const was = useRef(index);
  useEffect(() => {
    if (was.current !== index) land();
    was.current = index;
  }, [index]);
  const lens = wide ? 200 : 116;
  const small = wide ? 136 : 92;
  return (
    <div className={styles.loupe} data-testid="loupe">
      <div className={styles.large} data-shot={open.id}>
        <Ground color={open.color} />
        <div
          ref={stage}
          className={styles.stage}
          onPointerDown={(e) => {
            if (e.button !== 0) return;
            e.currentTarget.setPointerCapture(e.pointerId);
            follow(e);
          }}
          onPointerMove={(e) => e.currentTarget.hasPointerCapture(e.pointerId) && follow(e)}
        >
          <ItemPicture key={open.id} item={open} name="view" alt={open.file} />
          {room.w > 0 && (
            <motion.div className={styles.lens} style={{ x, y, marginLeft: -lens / 2, marginTop: -lens / 2 }} role="group" tabIndex={0} aria-label="Loupe. Move it with the arrow keys." onKeyDown={onKeyDown} data-testid="lens">
              <Round item={open} spot={spot} rested={rested} size={lens} />
            </motion.div>
          )}
        </div>
        <TurnButtons what={open.file} onTurn={(turns) => onTurn(open, turns)} over="corners" />
        <div className={`over ${styles.which}`}>
          <IconButton aria-label="Previous shot" disabled={index <= 0} onClick={pressed(() => onOpen(items[index - 1]))}>
            <BackIcon />
          </IconButton>
          <p role="status">
            Shot {number(index + 1)} of {number(items.length)}
          </p>
          <IconButton aria-label="Next shot" disabled={index === items.length - 1} onClick={pressed(() => onOpen(items[index + 1]))}>
            <NextIcon />
          </IconButton>
        </div>
      </div>
      <ul className={styles.shots} aria-label="The same spot in every shot">
        {items.map((item, i) => {
          const kept = keep.includes(item.id);
          const said = note(item);
          return (
            <li key={item.id}>
              <button
                aria-pressed={kept}
                aria-label={[`Keep ${item.file}`, `shot ${number(i + 1)}`, said?.toLowerCase()].filter(Boolean).join(", ")}
                aria-current={item === open || undefined}
                disabled={isLocked(item)}
                // Pointing at one with a mouse is enough to see it whole.
                onPointerEnter={(e) => e.pointerType === "mouse" && onOpen(item)}
                onClick={pressed(() => {
                  onOpen(item);
                  onKeep(item);
                })}
              >
                <Round item={item} spot={spot} rested={rested} size={small} />
                <span className={styles.keep}>
                  {kept && <CheckIcon />}
                  {isLocked(item) ? "Decided" : kept ? "Kept" : "Keep"}
                </span>
              </button>
              <p>
                {number(i + 1)}
                {said && <span className="muted"> {said}</span>}
              </p>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
