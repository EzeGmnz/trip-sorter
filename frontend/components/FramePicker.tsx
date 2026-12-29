"use client";

import { useEffect, useRef, useState, type PointerEvent } from "react";
import { api, fileUrl, type ApiError, type Frames, type Item } from "@/lib/api";
import { useFrame, useKeys } from "@/lib/hooks";
import { pressed } from "./ChoiceBar";
import { Dialog } from "./Dialog";
import { CloseIcon } from "./Icons";
import { ErrorNote, Loading } from "./States";
import { Button, IconButton } from "./ui";
import styles from "./FramePicker.module.css";

const size = ([w, h]: [number, number]) => `${w} × ${h}`;

/** Every frame of a Live Photo side by side. The one picked stands for it from then on, or the photo itself does. */
export function FramePicker({ trip, item, onClose }: { trip: number; item: Item; onClose: () => void }) {
  const [frames, setFrames] = useState<Frames>();
  const [error, setError] = useState<ApiError>();
  const [attempt, setAttempt] = useState(0);
  /** Which frame shows. Nothing is the photo itself. */
  const [at, setAt] = useState<number>();
  const [sliding, setSliding] = useState(false);
  const { pick, busy } = useFrame(trip);
  const strip = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let current = true;
    api<Frames>(`media/${item.id}/frame`, undefined, { timeout: 30000 }).then(
      (found) => {
        if (!current) return;
        setError(undefined);
        setFrames(found);
        const now = found.frame === null ? -1 : found.at.indexOf(found.frame);
        setAt(now < 0 ? undefined : now);
      },
      (e) => current && setError(e),
    );
    return () => {
      current = false;
    };
  }, [item.id, attempt]);

  // So the arrow keys and Enter act on the frames, not on the close button.
  useEffect(() => {
    if (frames) strip.current?.focus();
  }, [frames]);

  const total = frames?.at.length ?? 0;
  const chosen = at === undefined ? null : (frames?.at[at] ?? null);
  const same = chosen === frames?.frame;

  async function use() {
    if (!frames || busy) return;
    if (same || (await pick(item.id, chosen))) onClose();
  }

  const step = (by: number) => setAt((now) => Math.min(total - 1, Math.max(0, now === undefined ? Math.floor(total / 2) : now + by)));

  useKeys((e) => {
    if (!frames) return;
    if (e.key === "ArrowLeft") step(-1);
    else if (e.key === "ArrowRight") step(1);
    else if (e.key === "Home") setAt(0);
    else if (e.key === "End") setAt(total - 1);
    else if (e.key === "Enter") void use();
    else return;
    e.preventDefault();
  }, true);

  function slide(e: PointerEvent) {
    const box = strip.current!.getBoundingClientRect();
    setAt(Math.min(total - 1, Math.max(0, Math.floor(((e.clientX - box.x) / box.width) * total))));
  }

  return (
    <Dialog title="Choose a frame" onClose={onClose} full color={item.color}>
      <div className={styles.picker}>
        <header>
          <IconButton className="over" onClick={onClose} aria-label="Close without changing">
            <CloseIcon />
          </IconButton>
          {frames && (
            <p role="status">
              {at === undefined ? "Main photo" : `Frame ${at + 1} of ${total}`} <span className="muted">{size(at === undefined ? frames.main : frames.size)}</span>
            </p>
          )}
        </header>
        <div className={styles.large}>
          {!frames && (error ? <ErrorNote error={error} retry={() => setAttempt(attempt + 1)} /> : <Loading label="Reading the frames" />)}
          {frames && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={fileUrl(item, at === undefined ? "still" : `moment-${at}`)} alt={at === undefined ? "Main photo" : `Frame ${at + 1}`} draggable={false} />
          )}
        </div>
        {frames && (
          <>
            <div
              ref={strip}
              className={styles.strip}
              role="slider"
              tabIndex={0}
              data-off={at === undefined || undefined}
              aria-label="Frame"
              aria-valuemin={1}
              aria-valuemax={total}
              aria-valuenow={(at ?? Math.floor(total / 2)) + 1}
              aria-valuetext={at === undefined ? "Main photo" : `Frame ${at + 1} of ${total}`}
              onPointerDown={(e) => {
                if (e.button !== 0) return;
                e.currentTarget.setPointerCapture(e.pointerId);
                setSliding(true);
                slide(e);
              }}
              onPointerMove={(e) => sliding && slide(e)}
              onPointerUp={() => setSliding(false)}
              onPointerCancel={() => setSliding(false)}
            >
              {frames.at.map((_, i) => (
                // eslint-disable-next-line @next/next/no-img-element
                <img key={i} src={fileUrl(item, `moment-${i}`)} alt="" draggable={false} />
              ))}
              {at !== undefined && <span className={styles.marker} style={{ left: `${((at + 0.5) / total) * 100}%` }} />}
            </div>
            <div className={styles.bottom}>
              <Button disabled={at === undefined || busy} onClick={pressed(() => setAt(undefined))}>
                Main photo
              </Button>
              <Button kind="primary" disabled={same || busy} onClick={() => void use()}>
                {at === undefined ? "Use main photo" : "Use this frame"}
              </Button>
            </div>
          </>
        )}
      </div>
    </Dialog>
  );
}
