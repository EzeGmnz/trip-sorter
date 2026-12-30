"use client";

import { useEffect, useRef, useState, type CSSProperties, type PointerEvent, type RefObject } from "react";
import { fileUrl, type Item } from "@/lib/api";
import { useSize } from "@/lib/hooks";
import { useLit } from "@/lib/lit";
import { PHONE, pictureOf, type Source } from "@/lib/picture";
import { speedOf, type Vector } from "@/lib/swipe";
import { endSpin, TURN_TIME, turnedScale, useSpin } from "@/lib/turns";
import { useView, useZoomed, type LiveView } from "@/lib/view";
import { CLOSE, closeZoom, filled, isZoomed, panBy, place, stageOf, WHOLE, zoomAt, type Insets, type View } from "@/lib/zoom";
import { Button } from "./ui";
import styles from "./Photo.module.css";

const VIEW_SIZE = 2048;
const NOWHERE = { current: null };

/** An image that keeps trying, because phones drop off Wi-Fi. */
export function Picture({ src, srcSet, sizes, alt, className, lazy, style, onReady }: Source & { alt: string; className?: string; lazy?: boolean; style?: CSSProperties; /** Once it can be painted. */ onReady?: () => void }) {
  const [problem, setProblem] = useState<{ src: string; tries: number; down: boolean }>();
  const { tries, down } = problem?.src === src ? problem : { tries: 0, down: false };

  const retry = () => setProblem((p) => (p?.src === src && p.tries === tries && p.down ? { ...p, tries: tries + 1, down: false } : p));

  return (
    <>
      {!down && (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          key={tries}
          srcSet={srcSet}
          sizes={sizes}
          src={src}
          alt={alt}
          aria-hidden={!alt || undefined}
          className={className}
          style={style}
          draggable={false}
          decoding="async"
          loading={lazy ? "lazy" : undefined}
          onLoad={(e) => {
            if (tries) setProblem(undefined);
            if (onReady) e.currentTarget.decode().then(onReady, onReady);
          }}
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
          <Button kind="text" onPointerDown={(e) => e.stopPropagation()} onClick={retry} disabled={!down}>
            {down ? "Try again" : "Trying again"}
          </Button>
        </div>
      )}
    </>
  );
}

/**
 * A photo from the trip. Its thumbnail shows until the rest is there. It shows turned at once, and a new version
 * only takes over once it's ready to paint, so nothing flashes or jumps.
 */
export function ItemPicture({ item, name, alt, className, lazy }: { item: Item; name: "view" | "thumb"; alt: string; className?: string; lazy?: boolean }) {
  const spin = useSpin(item.id);
  const box = useRef<HTMLSpanElement>(null);
  const large = name === "view";
  const [shown, setShown] = useState(item);
  const [ready, setReady] = useState(false);
  // Thumbnails are square, so they keep their size when they turn. Measuring thousands of them would be slow.
  const room = useSize(large ? box : NOWHERE);
  const next = shown.v === item.v || spin?.pending ? undefined : item;
  const turned = spin && spin.item.v === shown.v ? spin : undefined;
  const style: CSSProperties | undefined = turned && { transition: `transform ${TURN_TIME}ms var(--ease)`, transform: `rotate(${turned.turns * 90}deg) scale(${turnedScale(turned.item, room, turned.turns)})` };
  // How bright it is isn't in the picture, so that changes without a new version.
  const lit = useLit((shown.v === item.v ? item : shown).look?.tone);
  const sourceOf = (m: Item): Source => (large ? pictureOf(m) : { src: fileUrl(m, name) });
  return (
    <span ref={box} className={styles.item} style={lit}>
      {large && !ready && (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={fileUrl(shown, "thumb")} alt="" aria-hidden className={className} style={style} draggable={false} onError={(e) => (e.currentTarget.hidden = true)} />
      )}
      {/* By version, so the one that was loading stays when the other goes. */}
      <Picture key={shown.v} {...sourceOf(shown)} alt={alt} className={className} lazy={lazy} style={style} onReady={large ? () => setReady(true) : undefined} />
      {next && (
        <Picture
          key={next.v}
          {...sourceOf(next)}
          alt=""
          className={className}
          lazy={lazy}
          style={{ opacity: 0 }}
          onReady={() => {
            setShown(next);
            setReady(true);
            endSpin(item.id);
          }}
        />
      )}
    </span>
  );
}

/**
 * Drawn at its zoomed size instead of with a scale transform, which Safari blurs.
 * The screen-size view shows until the full photo arrives, and that only loads when it would look sharper.
 */
export function ZoomLayers({ item, like = item, view, insets }: { item: Item; like?: Item; view: LiveView; insets?: Insets }) {
  const ref = useRef<HTMLDivElement>(null);
  const stage = stageOf(useSize(ref), insets);
  const full = fileUrl(item, "full");
  const [loaded, setLoaded] = useState<ReadonlySet<string>>(new Set());
  const at = place(item, stage, useView(view), like);
  const box = { width: at.w, height: at.h, transform: `translate3d(${at.x}px, ${at.y}px, 0)` };
  const longest = Math.max(at.w, at.h) * window.devicePixelRatio;
  // Each only loads when it would look sharper, over the one that's already there.
  const sharper = [...(longest > PHONE ? [fileUrl(item, "view")] : []), ...(longest > VIEW_SIZE || loaded.has(full) ? [full] : [])];

  const lit = useLit(item.look?.tone);
  return (
    <div ref={ref} className={styles.zoomed} style={lit} data-testid="zoomed">
      {stage.w > 0 && (
        <>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img {...pictureOf(item)} alt={item.file} style={box} draggable={false} />
          {sharper.map((src) => (
            // eslint-disable-next-line @next/next/no-img-element
            <img key={src} src={src} alt="" style={{ ...box, opacity: loaded.has(src) ? 1 : 0 }} draggable={false} decoding="async" onLoad={() => setLoaded((all) => new Set(all).add(src))} />
          ))}
          {sharper.includes(full) && !loaded.has(full) && <span className={styles.waiting}>Loading full detail</span>}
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
  view: LiveView;
  onTap: () => void;
  /** Room the controls take, which a whole photo stays clear of. */
  insets?: Insets;
  /** The photo covers the screen while nothing is zoomed. */
  fill?: boolean;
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
  const { item, like, view, onTap, swipe } = options;
  const gesture = useRef<Gesture>({ mode: "idle", points: new Map(), start: { x: 0, y: 0 }, startedAt: 0, samples: [], view: WHOLE, spread: 1, middle: { x: 0, y: 0 } });
  const lastTap = useRef<{ t: number; at: Vector; timer?: ReturnType<typeof setTimeout> }>(undefined);
  const latest = useRef(options);
  useEffect(() => {
    latest.current = options;
  });
  const zoomable = item.kind === "photo";

  const stage = () => stageOf({ w: ref.current!.offsetWidth, h: ref.current!.offsetHeight }, options.insets);
  /** Zooming starts from what's on screen, which is closer than the whole photo when it fills. */
  const seen = () => (options.fill && !isZoomed(view.get()) ? filled(item, stage()) : view.get());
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
      const { item: photo, like: other, view: live, insets, fill } = latest.current;
      const show = live.set;
      if (!e.ctrlKey && !isZoomed(live.get())) return;
      e.preventDefault();
      const room = stageOf({ w: element.offsetWidth, h: element.offsetHeight }, insets);
      const now = fill && !isZoomed(live.get()) ? filled(photo, room) : live.get();
      if (!e.ctrlKey) return show(panBy(photo, room, now, { x: -e.deltaX, y: -e.deltaY }, other));
      const box = element.getBoundingClientRect();
      const at = { x: e.clientX - box.x, y: e.clientY - box.y };
      const next = zoomAt(photo, room, now, at, at, Math.exp(-e.deltaY / 100), other);
      show(next.z < 1.02 ? WHOLE : next);
    };
    element.addEventListener("wheel", wheel, { passive: false });
    return () => element.removeEventListener("wheel", wheel);
  }, [ref, zoomable]);

  function tap(at: Vector, touch: boolean, now: number) {
    if (!touch || !zoomable) return onTap();
    const last = lastTap.current;
    clearTimeout(last?.timer);
    if (last && now - last.t < DOUBLE_TAP && Math.hypot(at.x - last.at.x, at.y - last.at.y) < 32) {
      lastTap.current = undefined;
      const from = seen();
      view.set(isZoomed(view.get()) ? WHOLE : zoomAt(item, stage(), from, local(at), local(at), closeZoom(like ?? item, stage()) / from.z, like));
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
    // When the finger did it, not when its turn came: on a busy phone a quick flick would look slow.
    const t = e.timeStamp;
    g.points.set(e.pointerId, at);
    if (g.points.size === 1) Object.assign(g, { mode: "press", start: at, startedAt: t, samples: [{ ...at, t }], view: view.get() });
    else if (g.points.size === 2) {
      if (g.mode === "swipe") swipe?.cancel();
      g.mode = zoomable ? "pinch" : "over";
      const [a, b] = [...g.points.values()];
      Object.assign(g, between(a, b), { view: seen() });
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
      view.set(zoomAt(item, stage(), g.view, local(g.middle), local(now.middle), now.spread / Math.max(1, g.spread), like));
      return;
    }
    if (g.points.size > 1) return;
    const by = { x: at.x - g.start.x, y: at.y - g.start.y };
    const zoomed = isZoomed(view.get());
    const swiping = swipe && !zoomed;
    if (g.mode === "press" && Math.hypot(by.x, by.y) > (swiping ? 3 : TAP_DISTANCE)) g.mode = zoomed ? "pan" : swiping ? "swipe" : "over";
    if (g.mode === "pan") view.set(panBy(item, stage(), g.view, by, like));
    if (g.mode === "swipe") {
      g.samples.push({ ...at, t: e.timeStamp });
      if (g.samples.length > 12) g.samples.shift();
      swipe?.move(by);
    }
  }

  function onPointerUp(e: PointerEvent) {
    const g = gesture.current;
    const from = g.points.get(e.pointerId);
    if (!g.points.delete(e.pointerId) || !from) return;
    if (g.mode === "pinch" && g.points.size === 1) {
      const now = view.get();
      if (now.z !== 0 && now.z < 1.05) {
        view.set(WHOLE);
        g.mode = "over";
      } else Object.assign(g, { mode: "pan", start: [...g.points.values()][0], view: now });
      return;
    }
    if (g.points.size) return;
    const { mode } = g;
    g.mode = "idle";
    const lifted = e.type === "pointerup";
    const at = lifted ? { x: e.clientX, y: e.clientY } : from;
    const by = { x: at.x - g.start.x, y: at.y - g.start.y };
    const now = e.timeStamp;
    const tapped = lifted && (mode === "press" || mode === "swipe") && Math.hypot(by.x, by.y) < TAP_DISTANCE && now - g.startedAt < TAP_TIME;
    if (mode === "swipe") {
      if (lifted && !tapped) swipe?.end(by, speedOf(g.samples, now));
      else swipe?.cancel();
    }
    if (tapped) tap(at, e.pointerType === "touch", now);
  }

  return { onPointerDown, onPointerMove, onPointerUp, onPointerCancel: onPointerUp, onLostPointerCapture: onPointerUp };
}

/** A photo that can be zoomed, alone or together with the ones it's compared with. */
export function Shot(props: GestureOptions) {
  const ref = useRef<HTMLDivElement>(null);
  const handlers = useGestures(ref, props);
  const { item, like, view } = props;
  const zoomed = useZoomed(view);
  return (
    <div ref={ref} className={styles.shot} {...handlers}>
      <ItemPicture item={item} name="view" alt={item.file} />
      {item.kind === "photo" && zoomed && <ZoomLayers item={item} like={like} view={view} />}
    </div>
  );
}

export const toggleZoom = (view: LiveView) => view.set(isZoomed(view.get()) ? WHOLE : CLOSE);
