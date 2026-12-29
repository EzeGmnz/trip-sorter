"use client";

import { useEffect, useRef, useState } from "react";
import { count } from "@/lib/format";
import { useKeys, hasModifier } from "@/lib/hooks";
import { reducedMotion } from "@/lib/motion";
import { Dialog } from "../Dialog";
import { BackIcon, CloseIcon, NextIcon, PauseIcon, PlayIcon, SoundIcon } from "../Icons";
import { Button, IconButton } from "../ui";
import { StoryPicture, useShown } from "./Frame";
import styles from "./share.module.css";

/** Held this long, a press stops it for as long as it lasts, instead of going on to the next. */
const HOLD = 220;
/** A picture that doesn't come doesn't stop the rest. */
const PATIENCE = 4000;

/** The stories one after another, the way Instagram shows them on a phone. */
export function StoryPlayer({ start, name, onClose }: { start: number; name: string; onClose: () => void }) {
  const { share, itemOf } = useShown();
  const { stories, sizes, videos } = share;
  const [at, setAt] = useState(Math.min(start, stories.length - 1));
  // Someone who asked for less movement starts it themselves.
  const [paused, setPaused] = useState(reducedMotion);
  const [held, setHeld] = useState(false);
  /** The stories that can be painted. The next one gets ready while this one shows. */
  const [ready, setReady] = useState<ReadonlySet<string>>(new Set());
  const [covered, setCovered] = useState(true);
  const [sound, setSound] = useState(false);
  const story = stories[at];
  const item = itemOf(story.photos[0]);
  const video = item?.kind === "video" ? item : undefined;
  const seconds = video?.seconds || sizes.seconds;
  const key = story.photos.join();
  const runs = !paused && !held && ready.has(key);
  const isReady = (which: string) => setReady((all) => (all.has(which) ? all : new Set(all).add(which)));

  const go = (by: number) => {
    const next = at + by;
    if (next >= stories.length) return onClose();
    setAt(Math.max(0, next));
  };

  useEffect(() => {
    const timer = setTimeout(() => isReady(key), PATIENCE);
    return () => clearTimeout(timer);
  }, [key]);

  useKeys((e) => {
    if (hasModifier(e)) return;
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (step) go(step);
    else if (e.key === " ") setPaused((p) => !p);
    else return;
    e.preventDefault();
  }, true);

  const press = useRef<{ timer: ReturnType<typeof setTimeout>; long: boolean }>(undefined);
  const release = () => {
    clearTimeout(press.current?.timer);
    setHeld(false);
  };
  const says = [
    video && !videos.cropped && "Videos aren't cropped in the folder yet.",
    share.about[story.photos[0]]?.hdr && (videos.hdr ? "HDR. Your screen may show it plainer." : "It's HDR, but its copy gets normal colors for now."),
    video?.look?.key && "It plays without its look here.",
  ].filter(Boolean);

  return (
    <Dialog title={`Story ${at + 1} of ${stories.length}`} onClose={onClose} full color={item?.color}>
      <div className={styles.player} style={{ "--ratio": sizes.story[0] / sizes.story[1] } as React.CSSProperties}>
        <div className={styles.screen}>
          <div className={styles.phone}>
            {stories.slice(at, at + 2).map((s, i) => (
              // The next one waits behind this one, so it's there at once.
              <div key={s.photos.join()} className={styles.frame} style={{ visibility: i ? "hidden" : undefined }}>
                <StoryPicture story={s} width={`min(100vw, ${(100 * sizes.story[0]) / sizes.story[1]}vh)`} play={i ? undefined : { on: runs, sound }} onReady={() => isReady(s.photos.join())} />
              </div>
            ))}
            <button
              className={styles.tap}
              aria-label="Next story"
              onPointerDown={(e) => {
                e.currentTarget.setPointerCapture(e.pointerId);
                const now = { long: false, timer: setTimeout(() => ((now.long = true), setHeld(true)), HOLD) };
                press.current = now;
              }}
              onPointerUp={release}
              onPointerCancel={release}
              onContextMenu={(e) => e.preventDefault()}
              onClick={(e) => {
                const long = press.current?.long;
                press.current = undefined;
                if (long) return;
                const box = e.currentTarget.getBoundingClientRect();
                // A key has no place, and means the next one.
                go(e.detail && e.clientX - box.x < box.width / 3 ? -1 : 1);
              }}
            />
            {covered && (
              <div className={styles.covered} aria-hidden="true" data-testid="covered">
                <span style={{ top: 0, height: `${100 * sizes.covered.top}%` }}>Under your name</span>
                <span style={{ bottom: 0, height: `${100 * sizes.covered.bottom}%` }}>Under the reply field</span>
              </div>
            )}
            <div className={styles.bars} aria-hidden="true">
              {stories.map((s, i) => (
                <span key={s.photos.join()}>{i === at ? <Bar key={key} seconds={seconds} on={runs} onEnd={() => go(1)} /> : <i style={{ transform: `scaleX(${i < at ? 1 : 0})` }} />}</span>
              ))}
            </div>
            <p className={styles.name} aria-hidden="true">
              <i />
              {name}
            </p>
          </div>
        </div>
        <div className={styles.under}>
          <div className={styles.tools}>
            <IconButton aria-label="Story before" disabled={at === 0} onClick={() => go(-1)}>
              <BackIcon />
            </IconButton>
            <IconButton aria-label={paused ? "Play" : "Pause"} onClick={() => setPaused(!paused)}>
              {paused ? <PlayIcon /> : <PauseIcon />}
            </IconButton>
            <IconButton aria-label="Next" disabled={at === stories.length - 1} onClick={() => go(1)}>
              <NextIcon />
            </IconButton>
            {video && (
              <IconButton aria-label={sound ? "Turn sound off" : "Turn sound on"} onClick={() => setSound(!sound)}>
                <SoundIcon on={sound} />
              </IconButton>
            )}
            <Button aria-pressed={covered} onClick={() => setCovered(!covered)}>
              {covered ? "Hide covered parts" : "Show covered parts"}
            </Button>
            <IconButton aria-label="Close" onClick={onClose}>
              <CloseIcon />
            </IconButton>
          </div>
          <p className="muted small" role="status">
            {at + 1} of {count(stories.length, "story", "stories")}
            {says.length > 0 && `. ${says.join(" ")}`}
          </p>
        </div>
      </div>
    </Dialog>
  );
}

/** Fills up while the story shows. It also says when to go on, so the two can't disagree. */
function Bar({ seconds, on, onEnd }: { seconds: number; on: boolean; onEnd: () => void }) {
  const bar = useRef<HTMLElement>(null);
  const run = useRef<Animation>(undefined);
  const ended = useRef(onEnd);
  useEffect(() => {
    ended.current = onEnd;
  });
  useEffect(() => {
    const animation = bar.current!.animate([{ transform: "scaleX(0)" }, { transform: "scaleX(1)" }], { duration: seconds * 1000, fill: "both" });
    animation.pause();
    animation.onfinish = () => ended.current();
    run.current = animation;
    return () => animation.cancel();
  }, [seconds]);
  useEffect(() => {
    if (on) run.current?.play();
    else run.current?.pause();
  }, [on, seconds]);
  return <i ref={bar} />;
}
