"use client";

import { animate, motion, useMotionValue, useMotionValueEvent, useTransform, type Transition, type ValueAnimationTransition } from "motion/react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { fileUrl, type Choice, type Item } from "@/lib/api";
import { finger } from "@/lib/live";
import { GLIDE, reducedMotion } from "@/lib/motion";
import { poster } from "@/lib/picture";
import { decide, EXIT, type Vector } from "@/lib/swipe";
import { useAway } from "@/lib/taken";
import { useSpin } from "@/lib/turns";
import { useZoomed, type LiveView } from "@/lib/view";
import { filled, place, type Insets } from "@/lib/zoom";
import { PlayIcon } from "./Icons";
import { ItemPicture, useGestures, ZoomLayers } from "./Photo";
import styles from "./SwipeCard.module.css";

/** Long enough for a card to be gone. The next one never waits for it. */
export const EXIT_TIME = 320;
const STILL = { x: 0, y: 0 };
/** Where cards went, so an undo brings each back from there. */
const exits = new Map<number, Vector>();

type Props = {
  item: Item;
  /** What it's called for someone who can't see it. */
  name: string;
  role: "current" | "next" | "leaving";
  /** Where the card is going, or where it comes back from after an undo. */
  toward?: Choice;
  view: LiveView;
  /** The size of the screen, and the room its controls take. */
  stage: { w: number; h: number };
  insets: Insets;
  /** Covers the screen instead of showing whole. */
  fill: boolean;
  sound: boolean;
  onSound: (on: boolean) => void;
  onChoose: (choice: Choice) => void;
  onHint: (choice: Choice | null) => void;
  onZoom: () => void;
};

/** Straight on from where the finger let go, until it's off the screen. */
function wayOut(size: { w: number; h: number }, choice: Choice, from: Vector): Vector {
  const to = { x: EXIT[choice].x * size.w * 1.15, y: EXIT[choice].y * size.h * 1.15 };
  const along = to.x ? from.x / to.x : from.y / to.y;
  const drift = along > 0.05 ? Math.min(1 / along, 4) : 1;
  return to.x ? { x: to.x, y: from.y * drift } : { x: from.x * drift, y: to.y };
}

export function togglePlay(player: HTMLVideoElement | null | undefined) {
  if (player?.paused) player.play().catch(() => {});
  else player?.pause();
}

export function SwipeCard({ item, name, role, toward, view, stage, insets, fill, sound, onSound, onChoose, onHint, onZoom }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const [paused, setPaused] = useState(false);
  const away = useAway();
  const [missing, setMissing] = useState(false);
  const mounted = useRef(false);
  const hint = useRef<Choice | null>(null);
  // These move the card without React drawing anything again.
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  /** A card is as large as the stage. Asking the browser in the middle of a drag would make it work out every style again. */
  const size = useRef(stage);
  useLayoutEffect(() => {
    if (stage.w) size.current = stage;
  }, [stage]);
  const rotate = useTransform(x, (now) => (size.current.w ? (now / size.current.w) * 9 : 0));
  /** Where the card was when the finger landed, and how fast it went when it let go. */
  const held = useRef<Vector>(undefined);
  const released = useRef<Vector>(STILL);
  const zoomed = useZoomed(view);
  const spin = useSpin(item.id);

  // The next photo shows through as this one moves away.
  const reveal = () => {
    // Only that one hears about it. Anything further up would pass it on to the whole screen.
    if (role === "current") ref.current?.parentElement?.querySelector<HTMLElement>("[data-next]")?.style.setProperty("--away", String(Math.min(1, Math.hypot(x.get(), y.get()) / 260)));
  };
  useMotionValueEvent(x, "change", reveal);
  useMotionValueEvent(y, "change", reveal);

  const go = useCallback(
    (to: Vector, transition: Transition, speed: Vector = STILL) => {
      if (reducedMotion()) {
        x.jump(to.x);
        y.jump(to.y);
        return;
      }
      animate(x, to.x, { ...transition, velocity: speed.x * 1000 } as ValueAnimationTransition);
      animate(y, to.y, { ...transition, velocity: speed.y * 1000 } as ValueAnimationTransition);
    },
    [x, y],
  );

  useLayoutEffect(() => {
    if (!size.current.w) size.current = { w: ref.current!.offsetWidth, h: ref.current!.offsetHeight };
    if (role === "leaving" && toward) {
      const to = wayOut(size.current, toward, { x: x.get(), y: y.get() });
      exits.set(item.id, to);
      go(to, { type: "spring", bounce: 0, visualDuration: 0.2 }, released.current);
    } else if (role === "current") {
      if (toward && !mounted.current) {
        const from = exits.get(item.id) ?? wayOut(size.current, toward, STILL);
        x.jump(from.x);
        y.jump(from.y);
      }
      go(STILL, GLIDE);
    }
    released.current = STILL;
    mounted.current = true;
  }, [role, toward, item.id, go, x, y]);

  const playing = role === "current" && item.kind === "video";
  useEffect(() => {
    const player = video.current;
    if (!playing || !player) return;
    player.muted = !sound;
    player.play().catch(() => {
      if (sound) onSound(false);
      else setPaused(true);
    });
    return () => player.pause();
  }, [playing, sound, onSound]);

  function show(next: Choice | null) {
    if (hint.current === next) return;
    hint.current = next;
    onHint(next);
  }

  const at = (by: Vector) => ({ x: held.current!.x + by.x, y: held.current!.y + by.y });

  const gestures = useGestures(ref, {
    item,
    view,
    insets,
    fill,
    onTap: () => (item.kind === "photo" ? onZoom() : togglePlay(video.current)),
    swipe: {
      move: (by) => {
        // A card that's still springing back is caught where it is.
        held.current ??= { x: x.get(), y: y.get() };
        finger.down = true;
        const now = at(by);
        x.set(now.x);
        y.set(now.y);
        show(decide(now, STILL, size.current));
      },
      end: (by, speed) => {
        const now = held.current ? at(by) : by;
        held.current = undefined;
        finger.down = false;
        show(null);
        const choice = decide(now, speed, size.current);
        released.current = choice ? speed : STILL;
        if (choice) onChoose(choice);
        else go(STILL, GLIDE, speed);
      },
      cancel: () => {
        held.current = undefined;
        finger.down = false;
        show(null);
        go(STILL, GLIDE);
      },
    },
  });

  // While it turns it shows whole, because the other way up it may not fill anything.
  const covers = fill && !spin;
  const crop = covers && stage.w ? place(item, stage, filled(item, stage)) : undefined;
  const frame = covers ? { inset: 0, "--fit": "cover", "--at": crop && `${crop.x}px ${crop.y}px` } : insets;
  return (
    <motion.div ref={ref} style={{ x, y, rotate }} className={`${styles.card} ${styles[role]}`} aria-hidden={role !== "current"} data-testid={role === "current" ? "card" : undefined} data-id={item.id} data-next={role === "next" || undefined} {...(role === "current" && gestures)}>
      <div className={styles.frame} style={frame as CSSProperties}>
        <ItemPicture item={item} name="view" alt={name} className={styles.photo} />
        {playing && (
          <video ref={video} className={styles.photo} src={fileUrl(item, "play")} poster={poster(item)} aria-label={name} muted playsInline loop preload="auto" onPlay={() => setPaused(false)} onPause={() => setPaused(true)} onError={() => setMissing(true)} />
        )}
      </div>
      {playing && missing && away && (
        <span className={styles.paused}>
          <span className="chip">This video is only on your Mac</span>
        </span>
      )}
      {playing && paused && !(missing && away) && (
        <span className={styles.paused}>
          <PlayIcon />
        </span>
      )}
      {role === "current" && item.kind === "photo" && zoomed && <ZoomLayers item={item} view={view} insets={insets} />}
    </motion.div>
  );
}
