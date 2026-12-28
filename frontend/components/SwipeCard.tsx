"use client";

import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent } from "react";
import { fileUrl, type Choice, type Item } from "@/lib/api";
import { decide, EXIT, speedOf, type Vector } from "@/lib/swipe";
import { PlayIcon } from "./Icons";
import { Picture, Zoomed } from "./Photo";
import styles from "./SwipeCard.module.css";

export const EXIT_TIME = 260;
const STILL = { x: 0, y: 0 };

type Props = {
  item: Item;
  role: "current" | "next" | "leaving";
  /** Where the card is going, or where it comes back from after an undo. */
  toward?: Choice;
  zoomed: boolean;
  sound: boolean;
  onSoundBlocked: () => void;
  onChoose: (choice: Choice) => void;
  onHint: (choice: Choice | null) => void;
  onTap: () => void;
};

type Drag = { id: number; x: number; y: number; t: number; w: number; h: number; hint: Choice | null; samples: { x: number; y: number; t: number }[] };

function move(card: HTMLElement, { x, y }: Vector, animated: boolean) {
  card.style.transition = animated ? `transform ${EXIT_TIME}ms cubic-bezier(0.2, 0.7, 0.3, 1)` : "none";
  card.style.transform = x || y ? `translate3d(${x}px, ${y}px, 0) rotate(${(x / card.offsetWidth) * 9}deg)` : "";
  // The next photo shows through as this one moves away.
  const away = Math.min(1, Math.hypot(x, y) / 260);
  card.parentElement?.style.setProperty("--away", String(away));
}

const offscreen = (card: HTMLElement, choice: Choice) => ({ x: EXIT[choice].x * card.offsetWidth * 1.15, y: EXIT[choice].y * card.offsetHeight * 1.15 });

export function SwipeCard({ item, role, toward, zoomed, sound, onSoundBlocked, onChoose, onHint, onTap }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag>(undefined);
  const video = useRef<HTMLVideoElement>(null);
  const [pan, setPan] = useState<Vector>(STILL);
  const [paused, setPaused] = useState(false);
  const mounted = useRef(false);

  useLayoutEffect(() => {
    const card = ref.current!;
    if (role === "leaving" && toward) {
      move(card, offscreen(card, toward), true);
      card.parentElement?.style.setProperty("--away", "0");
    } else if (role === "current") {
      if (toward && !mounted.current) {
        move(card, offscreen(card, toward), false);
        card.getBoundingClientRect();
      }
      move(card, STILL, true);
    }
    mounted.current = true;
  }, [role, toward]);

  const playing = role === "current" && item.kind === "video";
  useEffect(() => {
    const player = video.current;
    if (!playing || !player) return;
    player.muted = !sound;
    player.play().catch(() => {
      if (sound) onSoundBlocked();
      else setPaused(true);
    });
    return () => player.pause();
  }, [playing, sound, onSoundBlocked]);

  function down(e: PointerEvent<HTMLDivElement>) {
    if (role !== "current" || zoomed) return;
    if (drag.current) {
      // A second finger means it isn't a swipe.
      cancel();
      return;
    }
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const t = performance.now();
    drag.current = { id: e.pointerId, x: e.clientX, y: e.clientY, t, w: e.currentTarget.offsetWidth, h: e.currentTarget.offsetHeight, hint: null, samples: [{ x: e.clientX, y: e.clientY, t }] };
  }

  function drags(e: PointerEvent<HTMLDivElement>) {
    const d = drag.current;
    if (d?.id !== e.pointerId) return;
    const by = { x: e.clientX - d.x, y: e.clientY - d.y };
    d.samples.push({ x: e.clientX, y: e.clientY, t: performance.now() });
    if (d.samples.length > 12) d.samples.shift();
    move(ref.current!, by, false);
    const hint = decide(by, STILL, d);
    if (hint !== d.hint) {
      d.hint = hint;
      onHint(hint);
    }
  }

  function up(e: PointerEvent<HTMLDivElement>) {
    const d = drag.current;
    if (d?.id !== e.pointerId) return;
    drag.current = undefined;
    onHint(null);
    const now = performance.now();
    const by = { x: e.clientX - d.x, y: e.clientY - d.y };
    if (Math.hypot(by.x, by.y) < 8) {
      move(ref.current!, STILL, false);
      if (now - d.t < 400) tap();
      return;
    }
    const choice = decide(by, speedOf(d.samples, now), d);
    if (choice) onChoose(choice);
    else move(ref.current!, STILL, true);
  }

  function cancel() {
    if (!drag.current) return;
    drag.current = undefined;
    onHint(null);
    move(ref.current!, STILL, true);
  }

  function tap() {
    if (item.kind === "photo") {
      setPan(STILL);
      onTap();
      return;
    }
    const player = video.current;
    if (!player) return;
    if (player.paused) player.play().catch(() => {});
    else player.pause();
  }

  const name = item.kind === "video" ? `Video ${item.file}` : `Photo ${item.file}`;
  return (
    <div
      ref={ref}
      className={`${styles.card} ${styles[role]}`}
      aria-hidden={role !== "current"}
      data-testid={role === "current" ? "card" : undefined}
      data-id={item.id}
      onPointerDown={down}
      onPointerMove={drags}
      onPointerUp={up}
      onPointerCancel={cancel}
      onLostPointerCapture={cancel}
    >
      <Picture src={fileUrl(item, item.kind === "video" ? "frame2" : "view")} alt={name} className={styles.photo} />
      {playing && (
        <>
          <video
            ref={video}
            className={styles.photo}
            src={fileUrl(item, "play")}
            poster={fileUrl(item, "frame2")}
            aria-label={name}
            muted
            playsInline
            loop
            preload="auto"
            onPlay={() => setPaused(false)}
            onPause={() => setPaused(true)}
          />
          {paused && (
            <span className={styles.paused}>
              <PlayIcon />
            </span>
          )}
        </>
      )}
      {role === "current" && zoomed && <Zoomed item={item} pan={pan} onPan={setPan} onTap={onTap} />}
    </div>
  );
}
