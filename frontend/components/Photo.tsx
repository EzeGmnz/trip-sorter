"use client";

import { useRef, useState, type PointerEvent } from "react";
import { fileUrl, type Item } from "@/lib/api";
import { useSize } from "@/lib/hooks";
import type { Vector } from "@/lib/swipe";
import { place, usefulPan, zoomScale } from "@/lib/zoom";
import styles from "./Photo.module.css";

const RETRY_AFTER = 2500;

/** An image that keeps trying, because phones drop off Wi-Fi. */
export function Picture({ src, alt, className, lazy }: { src: string; alt: string; className?: string; lazy?: boolean }) {
  const [failed, setFailed] = useState<{ src: string; times: number }>();
  const times = failed?.src === src ? failed.times : 0;
  return (
    <>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        key={times}
        src={src}
        alt={alt}
        className={className}
        draggable={false}
        decoding="async"
        loading={lazy ? "lazy" : undefined}
        onError={() => setTimeout(() => setFailed({ src, times: times + 1 }), RETRY_AFTER)}
      />
      {times > 0 && !lazy && <span className={styles.waiting}>Waiting for this photo</span>}
    </>
  );
}

type ZoomProps = {
  item: Item;
  /** The shot whose subject size sets the zoom, so compared shots are equally close. */
  like?: Item;
  pan: Vector;
  onPan: (pan: Vector) => void;
  onTap?: () => void;
};

/**
 * Drawn at its zoomed size instead of with a scale transform, which Safari blurs.
 * The screen-size view shows until the full photo arrives.
 */
export function Zoomed({ item, like = item, pan, onPan, onTap }: ZoomProps) {
  const ref = useRef<HTMLDivElement>(null);
  const stage = useSize(ref);
  const drag = useRef<{ id: number; x: number; y: number; pan: Vector; moved: boolean }>(undefined);
  const full = fileUrl(item, "full");
  const [loaded, setLoaded] = useState("");
  const scale = zoomScale({ w: item.w, h: item.h, face: like.face }, stage);
  const at = place(item, stage, scale, pan);
  const box = { width: at.w, height: at.h, transform: `translate3d(${at.x}px, ${at.y}px, 0)` };

  function down(e: PointerEvent) {
    if (drag.current || e.button !== 0) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { id: e.pointerId, x: e.clientX, y: e.clientY, pan: usefulPan(item, stage, scale, pan), moved: false };
  }
  function move(e: PointerEvent) {
    const d = drag.current;
    if (d?.id !== e.pointerId) return;
    const [x, y] = [e.clientX - d.x, e.clientY - d.y];
    if (!d.moved && Math.hypot(x, y) < 6) return;
    d.moved = true;
    onPan(usefulPan(item, stage, scale, { x: d.pan.x + x, y: d.pan.y + y }));
  }
  function up(e: PointerEvent) {
    const d = drag.current;
    if (d?.id !== e.pointerId) return;
    drag.current = undefined;
    if (e.type === "pointerup" && !d.moved) onTap?.();
  }

  return (
    <div ref={ref} className={styles.zoomed} data-testid="zoomed" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
      {stage.w > 0 && (
        <>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={fileUrl(item, "view")} alt={item.file} style={box} draggable={false} />
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={full} alt="" style={{ ...box, opacity: loaded === full ? 1 : 0 }} draggable={false} onLoad={() => setLoaded(full)} />
          {loaded !== full && <span className={styles.waiting}>Loading full detail</span>}
        </>
      )}
    </div>
  );
}

type ShotProps = ZoomProps & { zoomed: boolean; onTap: () => void };

/** One of several photos being compared. All of them zoom and pan together. */
export function Shot({ zoomed, onTap, ...zoom }: ShotProps) {
  return zoomed ? (
    <Zoomed {...zoom} onTap={onTap} />
  ) : (
    <div className={styles.shot} onClick={onTap}>
      <Picture src={fileUrl(zoom.item, zoom.item.kind === "video" ? "frame2" : "view")} alt={zoom.item.file} />
    </div>
  );
}
