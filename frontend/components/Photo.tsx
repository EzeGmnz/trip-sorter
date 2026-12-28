"use client";

import { useEffect, useRef, useState, type PointerEvent, type RefObject } from "react";
import { fileUrl, type Item } from "@/lib/api";
import { useSize } from "@/lib/hooks";
import { speedOf, type Vector } from "@/lib/swipe";
import { CLOSE, closeZoom, isZoomed, panBy, place, WHOLE, zoomAt, type View } from "@/lib/zoom";
import styles from "./Photo.module.css";

const VIEW_SIZE = 2048;

export const poster = (item: Item) => fileUrl(item, item.kind === "video" ? "frame2" : "view");

/** An image that keeps trying, because phones drop off Wi-Fi. */
export function Picture({ src, alt, className, lazy }: { src: string; alt: string; className?: string; lazy?: boolean }) {
  const [problem, setProblem] = useState<{ src: string; tries: number; down: boolean }>();
  const { tries, down } = problem?.src === src ? problem : { tries: 0, down: false };

  const retry = () => setProblem((p) => (p?.src === src && p.tries === tries && p.down ? { ...p, tries: tries + 1, down: false } : p));

  return (
    <>
      {!down && (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          key={tries}
          src={src}
          alt={alt}
          className={className}
          draggable={false}
          decoding="async"
          loading={lazy ? "lazy" : undefined}
          onLoad={() => tries && setProblem(undefined)}
          onError={() => {
            setProblem({ src, tries, down: true });
            setTimeout(retry, Math.min(30000, 2500 * 2 ** tries));
          }}
        />
      )}
      {tries + Number(down) > 0 && !lazy && (
        <div className={styles.problem}>
          <p>This one didn&apos;t load</p>
          {/* The card behind it would otherwise take the press as the start of a swipe. */}
          <button className="text-button" onPointerDown={(e) => e.stopPropagation()} onClick={retry} disabled={!down}>
            {down ? "Try again" : "Trying again"}
          </button>
        </div>
      )}
    </>
  );
}

/**
 * Drawn at its zoomed size instead of with a scale transform, which Safari blurs.
 * The screen-size view shows until the full photo arrives, and that only loads when it would look sharper.
 */
export function ZoomLayers({ item, like = item, view }: { item: Item; like?: Item; view: View }) {
  const ref = useRef<HTMLDivElement>(null);
  const stage = useSize(ref);
  const full = fileUrl(item, "full");
  const [loaded, setLoaded] = useState("");
  const at = place(item, stage, view, like);
  const box = { width: at.w, height: at.h, transform: `translate3d(${at.x}px, ${at.y}px, 0)` };
  const detailed = Math.max(at.w, at.h) * window.devicePixelRatio > VIEW_SIZE;

  return (
    <div ref={ref} className={styles.zoomed} data-testid="zoomed">
      {stage.w > 0 && (
        <>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={fileUrl(item, "view")} alt={item.file} style={box} draggable={false} />
          {(detailed || loaded === full) && (
            <>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={full} alt="" style={{ ...box, opacity: loaded === full ? 1 : 0 }} draggable={false} decoding="async" onLoad={() => setLoaded(full)} />
              {loaded !== full && <span className={styles.waiting}>Loading full detail</span>}
            </>
          )}
        </>
      )}
    </div>
  );
}

export type Swipe = {
  move: (by: Vector) => void;
  end: (by: Vector, speed: Vector) => void;
  cancel: () => void;
};

type GestureOptions = {
  item: Item;
  like?: Item;
  view: View;
  onView: (view: View) => void;
  onTap: () => void;
  /** What one finger does while the whole photo shows. */
  swipe?: Swipe;
};

type Gesture = {
  mode: "idle" | "press" | "swipe" | "pan" | "pinch" | "over";
  points: Map<number, Vector>;
  start: Vector;
  startedAt: number;
  samples: (Vector & { t: number })[];
  view: View;
  spread: number;
  middle: Vector;
};

const TAP_DISTANCE = 8;
const TAP_TIME = 400;
const DOUBLE_TAP = 280;
/** Safari's swipe back starts here, and shouldn't also move the photo. */
const EDGE = 16;

const between = (a: Vector, b: Vector) => ({ spread: Math.hypot(a.x - b.x, a.y - b.y), middle: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } });

/**
 * One finger swipes, or pans when zoomed. Two fingers zoom, and nothing after a second finger touches
 * counts as a swipe until all of them lift. A tap goes close on the subject and a double tap on that spot.
 */
export function useGestures(ref: RefObject<HTMLElement | null>, options: GestureOptions) {
  const { item, like, view, onView, onTap, swipe } = options;
  const gesture = useRef<Gesture>({ mode: "idle", points: new Map(), start: { x: 0, y: 0 }, startedAt: 0, samples: [], view: WHOLE, spread: 1, middle: { x: 0, y: 0 } });
  const lastTap = useRef<{ t: number; at: Vector; timer?: ReturnType<typeof setTimeout> }>(undefined);
  const latest = useRef(options);
  useEffect(() => {
    latest.current = options;
  });
  const zoomable = item.kind === "photo";

  const stage = () => ({ w: ref.current!.offsetWidth, h: ref.current!.offsetHeight });
  const local = (p: Vector) => {
    const box = ref.current!.getBoundingClientRect();
    return { x: p.x - box.x, y: p.y - box.y };
  };

  useEffect(() => {
    const g = gesture.current;
    const abandon = () => {
      if (g.mode === "swipe") latest.current.swipe?.cancel();
      g.points.clear();
      g.mode = "idle";
    };
    // Turning the phone or leaving the app ends a gesture without lifting the finger.
    const hidden = () => document.hidden && abandon();
    window.addEventListener("resize", abandon);
    window.addEventListener("blur", abandon);
    document.addEventListener("visibilitychange", hidden);
    return () => {
      abandon();
      clearTimeout(lastTap.current?.timer);
      window.removeEventListener("resize", abandon);
      window.removeEventListener("blur", abandon);
      document.removeEventListener("visibilitychange", hidden);
    };
  }, []);

  useEffect(() => {
    const element = ref.current;
    if (!element || !zoomable) return;
    // A pinch on a trackpad arrives as a wheel event with Control held.
    const wheel = (e: WheelEvent) => {
      const { item: photo, like: other, view: now, onView: show } = latest.current;
      if (!e.ctrlKey && !isZoomed(now)) return;
      e.preventDefault();
      const room = { w: element.offsetWidth, h: element.offsetHeight };
      if (!e.ctrlKey) return show(panBy(photo, room, now, { x: -e.deltaX, y: -e.deltaY }, other));
      const box = element.getBoundingClientRect();
      const at = { x: e.clientX - box.x, y: e.clientY - box.y };
      const next = zoomAt(photo, room, now, at, at, Math.exp(-e.deltaY / 100), other);
      show(next.z < 1.02 ? WHOLE : next);
    };
    element.addEventListener("wheel", wheel, { passive: false });
    return () => element.removeEventListener("wheel", wheel);
  }, [ref, zoomable]);

  function tap(at: Vector, touch: boolean) {
    if (!touch || !zoomable) return onTap();
    const now = performance.now();
    const last = lastTap.current;
    clearTimeout(last?.timer);
    if (last && now - last.t < DOUBLE_TAP && Math.hypot(at.x - last.at.x, at.y - last.at.y) < 32) {
      lastTap.current = undefined;
      onView(isZoomed(view) ? WHOLE : zoomAt(item, stage(), WHOLE, local(at), local(at), closeZoom(like ?? item, stage()), like));
      return;
    }
    lastTap.current = { t: now, at, timer: setTimeout(() => latest.current.onTap(), DOUBLE_TAP) };
  }

  function onPointerDown(e: PointerEvent) {
    const g = gesture.current;
    if (e.button !== 0) return;
    const touch = e.pointerType === "touch";
    if (touch && swipe && !g.points.size && e.clientX < EDGE) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const at = { x: e.clientX, y: e.clientY };
    const t = performance.now();
    g.points.set(e.pointerId, at);
    if (g.points.size === 1) Object.assign(g, { mode: "press", start: at, startedAt: t, samples: [{ ...at, t }], view });
    else if (g.points.size === 2) {
      if (g.mode === "swipe") swipe?.cancel();
      g.mode = zoomable ? "pinch" : "over";
      const [a, b] = [...g.points.values()];
      Object.assign(g, between(a, b), { view });
    }
  }

  function onPointerMove(e: PointerEvent) {
    const g = gesture.current;
    if (!g.points.has(e.pointerId)) return;
    const at = { x: e.clientX, y: e.clientY };
    g.points.set(e.pointerId, at);
    if (g.mode === "pinch") {
      const [a, b] = [...g.points.values()];
      const now = between(a, b);
      onView(zoomAt(item, stage(), g.view, local(g.middle), local(now.middle), now.spread / Math.max(1, g.spread), like));
      return;
    }
    if (g.points.size > 1) return;
    const by = { x: at.x - g.start.x, y: at.y - g.start.y };
    const swiping = swipe && !isZoomed(view);
    if (g.mode === "press" && Math.hypot(by.x, by.y) > (swiping ? 3 : TAP_DISTANCE)) g.mode = isZoomed(view) ? "pan" : swiping ? "swipe" : "over";
    if (g.mode === "pan") onView(panBy(item, stage(), g.view, by, like));
    if (g.mode === "swipe") {
      g.samples.push({ ...at, t: performance.now() });
      if (g.samples.length > 12) g.samples.shift();
      swipe?.move(by);
    }
  }

  function onPointerUp(e: PointerEvent) {
    const g = gesture.current;
    const from = g.points.get(e.pointerId);
    if (!g.points.delete(e.pointerId) || !from) return;
    if (g.mode === "pinch" && g.points.size === 1) {
      if (view.z !== 0 && view.z < 1.05) {
        onView(WHOLE);
        g.mode = "over";
      } else Object.assign(g, { mode: "pan", start: [...g.points.values()][0], view });
      return;
    }
    if (g.points.size) return;
    const { mode } = g;
    g.mode = "idle";
    const lifted = e.type === "pointerup";
    const at = lifted ? { x: e.clientX, y: e.clientY } : from;
    const by = { x: at.x - g.start.x, y: at.y - g.start.y };
    const now = performance.now();
    const tapped = lifted && (mode === "press" || mode === "swipe") && Math.hypot(by.x, by.y) < TAP_DISTANCE && now - g.startedAt < TAP_TIME;
    if (mode === "swipe") {
      if (lifted && !tapped) swipe?.end(by, speedOf(g.samples, now));
      else swipe?.cancel();
    }
    if (tapped) tap(at, e.pointerType === "touch");
  }

  return { onPointerDown, onPointerMove, onPointerUp, onPointerCancel: onPointerUp, onLostPointerCapture: onPointerUp };
}

/** A photo that can be zoomed, alone or together with the ones it's compared with. */
export function Shot(props: GestureOptions) {
  const ref = useRef<HTMLDivElement>(null);
  const handlers = useGestures(ref, props);
  const { item, like, view } = props;
  return (
    <div ref={ref} className={styles.shot} {...handlers}>
      <Picture src={poster(item)} alt={item.file} />
      {item.kind === "photo" && isZoomed(view) && <ZoomLayers item={item} like={like} view={view} />}
    </div>
  );
}

export const nextZoom = (view: View): View => (isZoomed(view) ? WHOLE : CLOSE);
