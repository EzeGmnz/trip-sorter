"use client";

import { useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from "react";
import type { Item } from "@/lib/api";
import { count, number } from "@/lib/format";
import { useEdit, useLoadWhenVisible, useSize, useStore } from "@/lib/hooks";
import { useLit } from "@/lib/lit";
import { lookOf, looksStore, tryUrl } from "@/lib/looks";
import { AS_IT_IS, CURVES, changes, sameTone, type Curve, type Tone } from "@/lib/tone";
import { ALL, asTrim, CORNERS, fitted, moved, resized, sameTrim, shaped, STEEPEST, wholeSize, type Box, type Corner } from "@/lib/trim";
import { pressed } from "./ChoiceBar";
import { Dialog } from "./Dialog";
import { CloseIcon, LargerIcon, SmallerIcon } from "./Icons";
import tryStyles from "./LookTry.module.css";
import styles from "./PhotoEdit.module.css";
import { Button, IconButton, Segmented } from "./ui";

const SHAPES = { free: "Free", whole: "Original", "4:5": "4:5", "1:1": "1:1", "9:16": "9:16", "16:9": "16:9" };
type Shape = keyof typeof SHAPES;
const ratioOf = (shape: Shape, [w, h]: [number, number]) => {
  if (shape === "free") return undefined;
  if (shape === "whole") return w / h;
  const [a, b] = shape.split(":").map(Number);
  return a / b;
};
const signed = (v: number, digits = 0) => (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(digits);
/** How far an arrow key moves the frame, as a share of the photo. */
const NUDGE = 0.01;

type Props = { trip: number; /** Photos that can be opened. */ items: Item[]; onClose: () => void; onDone?: () => void };

/** Brightness, contrast and a curve for some photos, and a crop for a single one. Only their copies and what's shown change. */
export function PhotoEdit({ trip, items, onClose, onDone }: Props) {
  const { edit, busy } = useEdit(trip);
  const { data } = useStore(looksStore);
  useLoadWhenVisible(looksStore.refresh);
  const item = items[0];
  const alone = items.length === 1;
  const alike = items.every((m) => sameTone(m.look?.tone, item.look?.tone));
  const before = item.look?.trim ?? null;
  const size = wholeSize(item.w || 3, item.h || 2, before);

  const [cropping, setCropping] = useState(false);
  const [tone, setTone] = useState<Tone>((alike && item.look?.tone) || AS_IT_IS);
  const [touched, setTouched] = useState(false);
  const [angle, setAngle] = useState(before?.angle ?? 0);
  /** What was framed by hand. The angle only takes from it what would be empty, so going back to level gives that back. */
  const [framed, setFramed] = useState<Box>(before?.box ?? ALL);
  const [shape, setShape] = useState<Shape>("free");
  const [held, setHeld] = useState(false);
  /** Shows it as it was taken until pressed again. Holding the photo does the same for as long as it lasts. */
  const [showBefore, setShowBefore] = useState(false);

  const box = fitted(framed, angle, size);
  const trim = asTrim(angle, box);
  const toneChanged = alike ? !sameTone(tone, item.look?.tone) : touched;
  const trimChanged = alone && !sameTrim(trim, before);
  const adjust = (change: Partial<Tone>) => {
    setTone({ ...tone, ...change });
    setShowBefore(false);
    setTouched(true);
  };
  const level = (to: number) => setAngle(Math.min(STEEPEST, Math.max(-STEEPEST, Math.round(to * 10) / 10)));

  async function save() {
    if (await edit({ ids: items.map((m) => m.id), ...(toneChanged ? { tone: changes(tone) ? tone : null } : {}), ...(trimChanged ? { trim } : {}) })) {
      onClose();
      onDone?.();
    }
  }

  function reset() {
    if (cropping) {
      setAngle(0);
      setFramed(ALL);
      setShape("free");
    } else {
      setTone(AS_IT_IS);
      setTouched(true);
    }
  }

  const look = lookOf(item, data?.looks);
  return (
    <Dialog title={alone ? "Edit photo" : "Edit photos"} onClose={onClose} full color={item.color}>
      <div className={styles.edit}>
        <header>
          <IconButton className="over" onClick={onClose} aria-label="Close without changing" data-autofocus>
            <CloseIcon />
          </IconButton>
          {alone ? (
            <Segmented
              label="What to edit"
              value={cropping ? "crop" : "light"}
              onChange={(v) => setCropping(v === "crop")}
              options={[
                { value: "light", label: "Light" },
                { value: "crop", label: "Crop" },
              ]}
            />
          ) : (
            <p>For {count(items.length, "photo")}</p>
          )}
          <span className="muted small">{cropping && [size[0] * box[2], size[1] * box[3]].map((v) => number(Math.round(v))).join(" × ")}</span>
        </header>

        <Stage
          before={!cropping && changes(tone) ? showBefore : undefined}
          onBefore={setShowBefore}
          item={item}
          size={size}
          box={box}
          angle={angle}
          tone={held || showBefore ? null : tone}
          cropping={cropping}
          look={look && { src: tryUrl(item, look, "whole"), strength: item.look!.strength }}
          onHold={setHeld}
          ratio={ratioOf(shape, size)}
          onFrame={setFramed}
        />

        <div className={styles.controls}>
          {cropping ? (
            <>
              <div className={`${tryStyles.strength} ${styles.level}`}>
                <IconButton aria-label="A little to the left" disabled={angle <= -STEEPEST} onClick={pressed(() => level(angle - 0.1))}>
                  <SmallerIcon />
                </IconButton>
                <label>
                  <span className={styles.named}>Straighten</span>
                  <input type="range" min={-STEEPEST} max={STEEPEST} step={0.1} value={angle} aria-valuetext={`${signed(angle, 1)}°`} onChange={(e) => level(Number(e.target.value))} />
                </label>
                <IconButton aria-label="A little to the right" disabled={angle >= STEEPEST} onClick={pressed(() => level(angle + 0.1))}>
                  <LargerIcon />
                </IconButton>
                <output>{signed(angle, 1)}°</output>
              </div>
              <div className={styles.shapes} role="radiogroup" aria-label="Shape">
                {(Object.keys(SHAPES) as Shape[]).map((s) => (
                  <button
                    key={s}
                    role="radio"
                    aria-checked={shape === s}
                    onClick={pressed(() => {
                      setShape(s);
                      const ratio = ratioOf(s, size);
                      if (ratio) setFramed(shaped(framed, ratio, 0, size));
                    })}
                  >
                    {SHAPES[s]}
                  </button>
                ))}
              </div>
            </>
          ) : (
            <>
              <Slider name="Brightness" value={tone.brightness} onChange={(brightness) => adjust({ brightness })} />
              <Slider name="Contrast" value={tone.contrast} onChange={(contrast) => adjust({ contrast })} />
              <div className={tryStyles.looks} role="radiogroup" aria-label="Curve">
                {(Object.keys(CURVES) as Curve[]).map((curve) => (
                  <CurveOption key={curve} item={item} tone={{ ...tone, curve }} on={tone.curve === curve} onPick={() => adjust({ curve })}>
                    {CURVES[curve]}
                  </CurveOption>
                ))}
              </div>
            </>
          )}
          <div className={styles.bottom}>
            <Button disabled={busy || (cropping ? !trim : !changes(tone) && alike)} onClick={pressed(reset)}>
              {cropping ? "Show all of it" : "As it was taken"}
            </Button>
            <Button kind="primary" disabled={busy || !(toneChanged || trimChanged)} onClick={() => void save()}>
              Save
            </Button>
          </div>
        </div>
      </div>
    </Dialog>
  );
}

function Slider({ name, value, onChange }: { name: string; value: number; onChange: (value: number) => void }) {
  return (
    <div className={tryStyles.strength}>
      <label>
        <span className={styles.named}>{name}</span>
        <input type="range" min={-100} max={100} value={value} aria-valuetext={signed(value)} onChange={(e) => onChange(Number(e.target.value))} />
      </label>
      <output>{signed(value)}</output>
    </div>
  );
}

function CurveOption({ item, tone, on, onPick, children }: { item: Item; tone: Tone; on: boolean; onPick: () => void; children: string }) {
  const lit = useLit(tone);
  return (
    <button role="radio" aria-checked={on} onClick={pressed(onPick)}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={tryUrl(item, null, "small")} alt="" draggable={false} style={lit} />
      <span>{children}</span>
    </button>
  );
}

type StageProps = {
  item: Item;
  /** All of the photo, in pixels. */ size: [number, number];
  box: Box;
  angle: number;
  tone: Tone | null;
  cropping: boolean;
  /** Whether it shows without its light, or nothing when it has none. */ before?: boolean;
  onBefore: (before: boolean) => void;
  look?: { src: string; strength: number };
  onHold: (held: boolean) => void;
  ratio?: number;
  onFrame: (box: Box) => void;
};

const NAMES: Record<Corner, string> = { nw: "Top left", ne: "Top right", sw: "Bottom left", se: "Bottom right" };

/** All of the photo with a frame on it while it's being cropped, and only what's in the frame otherwise. */
function Stage({ item, size: [w, h], box, angle, tone, cropping, before, onBefore, look, onHold, ratio, onFrame }: StageProps) {
  const ref = useRef<HTMLDivElement>(null);
  const room = useSize(ref);
  const lit = useLit(tone);
  const [failed, setFailed] = useState<string>();
  const start = useRef<{ x: number; y: number; box: Box; corner?: Corner }>(undefined);
  const view = cropping ? ALL : box;
  const gap = cropping ? 40 : 0;
  const scale = Math.max(0, Math.min((room.w - gap) / (view[2] * w), (room.h - gap) / (view[3] * h)));
  const [wide, high] = [w * scale, h * scale];
  const whole = tryUrl(item, null, "whole");
  const place = ([left, top, width, height]: Box): CSSProperties => ({ left: left * wide, top: top * high, width: width * wide, height: height * high });

  const take = (e: PointerEvent, corner?: Corner) => {
    if (e.button !== 0) return;
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    start.current = { x: e.clientX, y: e.clientY, box, corner };
  };
  const drag = (e: PointerEvent) => {
    const from = start.current;
    if (!from) return;
    e.stopPropagation();
    const by = [(e.clientX - from.x) / wide, (e.clientY - from.y) / high] as const;
    onFrame(from.corner ? resized(from.box, from.corner, ...by, ratio, angle, [w, h]) : moved(from.box, ...by, angle, [w, h]));
  };
  const drop = () => (start.current = undefined);
  const keys = (e: KeyboardEvent, corner?: Corner) => {
    const by = { ArrowLeft: [-NUDGE, 0], ArrowRight: [NUDGE, 0], ArrowUp: [0, -NUDGE], ArrowDown: [0, NUDGE] }[e.key];
    if (!by) return;
    e.preventDefault();
    e.stopPropagation();
    onFrame(corner ? resized(box, corner, by[0], by[1], ratio, angle, [w, h]) : moved(box, by[0], by[1], angle, [w, h]));
  };

  return (
    <div ref={ref} className={styles.stage}>
      {scale > 0 && (
        <div className={styles.window} data-cut={!cropping || undefined} style={{ width: view[2] * wide, height: view[3] * high }}>
          <div className={styles.all} style={{ left: -view[0] * wide, top: -view[1] * high, width: wide, height: high, ...lit }}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={whole} alt={item.file} draggable={false} style={{ transform: `rotate(${angle}deg)` }} onError={() => setFailed(whole)} />
            {look && failed !== look.src && (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={look.src} alt="" draggable={false} data-testid="look" style={{ transform: `rotate(${angle}deg)`, opacity: look.strength / 100 }} onError={() => setFailed(look.src)} />
            )}
          </div>
          {cropping ? (
            <div className={styles.frame} style={place(box)} data-testid="frame" role="group" tabIndex={0} aria-label="What stays. Arrow keys move it" onPointerDown={(e) => take(e)} onPointerMove={drag} onPointerUp={drop} onPointerCancel={drop} onKeyDown={(e) => e.target === e.currentTarget && keys(e)}>
              <i />
              {CORNERS.map((c) => (
                <button key={c} className={styles.corner} data-at={c} aria-label={`${NAMES[c]} corner. Arrow keys move it`} onPointerDown={(e) => take(e, c)} onPointerMove={drag} onPointerUp={drop} onPointerCancel={drop} onKeyDown={(e) => keys(e, c)} />
              ))}
            </div>
          ) : (
            <button
              className={styles.hold}
              aria-label="Hold to see it without brightness, contrast and curve"
              onPointerDown={(e) => {
                e.currentTarget.setPointerCapture(e.pointerId);
                onHold(true);
              }}
              onPointerUp={() => onHold(false)}
              onPointerCancel={() => onHold(false)}
              onKeyDown={(e) => e.key === " " && onHold(true)}
              onKeyUp={() => onHold(false)}
              onBlur={() => onHold(false)}
              onContextMenu={(e) => e.preventDefault()}
            />
          )}
        </div>
      )}
      {before !== undefined && (
        <Button className={tryStyles.before} aria-pressed={before} onClick={pressed(() => onBefore(!before))}>
          Before
        </Button>
      )}
      {(failed === whole || (look && failed === look.src)) && (
        <p className={`chip ${styles.said}`} role="status">
          {failed === whole ? "This one can't be shown now. Try again in a moment." : "Its look isn't shown here yet. Open Look once to see it."}
        </p>
      )}
    </div>
  );
}
