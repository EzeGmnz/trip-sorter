"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { fileUrl, type Choice, type Item } from "@/lib/api";
import { decide, EXIT, type Vector } from "@/lib/swipe";
import { isZoomed, type View } from "@/lib/zoom";
import { PlayIcon } from "./Icons";
import { Picture, poster, useGestures, ZoomLayers } from "./Photo";
import styles from "./SwipeCard.module.css";

export const EXIT_TIME = 200;
const STILL = { x: 0, y: 0 };

type Props = {
  item: Item;
  role: "current" | "next" | "leaving";
  /** Where the card is going, or where it comes back from after an undo. */
  toward?: Choice;
  view: View;
  onView: (view: View) => void;
  sound: boolean;
  onSound: (on: boolean) => void;
  onChoose: (choice: Choice) => void;
  onHint: (choice: Choice | null) => void;
  onZoom: () => void;
};

function move(card: HTMLElement, { x, y }: Vector, animated: boolean) {
  card.style.transition = animated ? `transform ${EXIT_TIME}ms var(--ease)` : "none";
  card.style.transform = x || y ? `translate3d(${x}px, ${y}px, 0) rotate(${(x / card.offsetWidth) * 9}deg)` : "";
  // The next photo shows through as this one moves away.
  const away = Math.min(1, Math.hypot(x, y) / 260);
  card.parentElement?.style.setProperty("--away", String(away));
}

const sizeOf = (card: HTMLElement) => ({ w: card.offsetWidth, h: card.offsetHeight });
const offscreen = (card: HTMLElement, choice: Choice) => ({ x: EXIT[choice].x * card.offsetWidth * 1.15, y: EXIT[choice].y * card.offsetHeight * 1.15 });

export function togglePlay(player: HTMLVideoElement | null | undefined) {
  if (player?.paused) player.play().catch(() => {});
  else player?.pause();
}

export function SwipeCard({ item, role, toward, view, onView, sound, onSound, onChoose, onHint, onZoom }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const [paused, setPaused] = useState(false);
  const mounted = useRef(false);
  const hint = useRef<Choice | null>(null);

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

  const gestures = useGestures(ref, {
    item,
    view,
    onView,
    onTap: () => (item.kind === "photo" ? onZoom() : togglePlay(video.current)),
    swipe: {
      move: (by) => {
        move(ref.current!, by, false);
        show(decide(by, STILL, sizeOf(ref.current!)));
      },
      end: (by, speed) => {
        show(null);
        const choice = decide(by, speed, sizeOf(ref.current!));
        if (choice) onChoose(choice);
        else move(ref.current!, STILL, true);
      },
      cancel: () => {
        show(null);
        move(ref.current!, STILL, true);
      },
    },
  });

  const name = item.kind === "video" ? `Video ${item.file}` : `Photo ${item.file}`;
  return (
    <div
      ref={ref}
      className={`${styles.card} ${styles[role]}`}
      aria-hidden={role !== "current"}
      data-testid={role === "current" ? "card" : undefined}
      data-id={item.id}
      {...(role === "current" && gestures)}
    >
      <Picture src={poster(item)} alt={name} className={styles.photo} />
      {playing && (
        <>
          <video
            ref={video}
            className={styles.photo}
            src={fileUrl(item, "play")}
            poster={poster(item)}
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
      {role === "current" && item.kind === "photo" && isZoomed(view) && <ZoomLayers item={item} view={view} />}
    </div>
  );
}
