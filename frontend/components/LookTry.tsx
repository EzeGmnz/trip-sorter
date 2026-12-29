"use client";

import { useState, type ReactNode } from "react";
import type { Item, Look } from "@/lib/api";
import { tryUrl, whatsLost, whyNot } from "@/lib/looks";
import { pressed } from "./ChoiceBar";
import { BackIcon, NextIcon } from "./Icons";
import { Button, IconButton } from "./ui";
import styles from "./LookTry.module.css";

/** What's picked but not saved. `follow` gives photos what the trip has. */
export type Trying = { id: number | null; strength: number; follow?: boolean };

type Props = {
  /** The photos it's for, or some of a trip to try it on. */ items: Item[];
  looks: Look[];
  value: Trying;
  onChange: (value: Trying) => void;
  /** What the trip has, when these photos can follow it. */ trip?: { look?: Look; strength: number };
  children?: ReactNode;
};

const USUAL = [70, 100];

/**
 * Tries looks on a photo. Each look is one picture at full strength over the photo as it is, so the strength changes at once and
 * without asking the Mac. Mixed this way it's within 2 of 255 levels of what the copies get.
 */
export function LookTry({ items, looks, value, onChange, trip, children }: Props) {
  const [at, setAt] = useState(0);
  const [held, setHeld] = useState(false);
  const [ready, setReady] = useState<string>();
  const [failed, setFailed] = useState<string>();
  const item = items[Math.min(at, items.length - 1)];
  const look = value.follow ? trip?.look : looks.find((l) => l.id === value.id);
  const strength = value.follow ? (trip?.strength ?? 100) : value.strength;
  const reason = look && whyNot(look, item);
  const src = look && !reason ? tryUrl(item, look) : undefined;
  // The ones that can't go on any of these come last.
  const ordered = [...looks].sort((a, b) => Number(items.every((m) => whyNot(a, m))) - Number(items.every((m) => whyNot(b, m))));
  const it = item.kind === "video" ? "video" : "photo";
  const pick = (id: number | null) => onChange({ id, strength: value.strength || 100 });
  const said = failed && [src, tryUrl(item, null)].includes(failed) ? "This one can't be shown now. If its original is on a drive, connect it and try again." : reason || (src && ready !== src ? "Putting the look on" : held && src ? "Without the look" : "");

  return (
    <div className={styles.try}>
      <div className={styles.stage}>
        <button
          className={styles.picture}
          aria-label={`Hold to see the ${it} without the look`}
          disabled={!src}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            setHeld(true);
          }}
          onPointerUp={() => setHeld(false)}
          onPointerCancel={() => setHeld(false)}
          onKeyDown={(e) => e.key === " " && setHeld(true)}
          onKeyUp={() => setHeld(false)}
          onBlur={() => setHeld(false)}
          onContextMenu={(e) => e.preventDefault()}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img key={item.id} src={tryUrl(item, null)} alt={item.file} draggable={false} onError={() => setFailed(tryUrl(item, null))} />
          {src && (
            // eslint-disable-next-line @next/next/no-img-element
            <img key={src} src={src} alt="" draggable={false} data-testid="look" style={{ opacity: held || ready !== src ? 0 : strength / 100 }} onLoad={() => setReady(src)} onError={() => setFailed(src)} />
          )}
        </button>
        {said && (
          <p className={`chip ${styles.said}`} role="status">
            {said}
          </p>
        )}
        {items.length > 1 && (
          <div className={`panel ${styles.step}`}>
            <IconButton className="over" aria-label="Try it on the one before" disabled={at === 0} onClick={pressed(() => setAt(at - 1))}>
              <BackIcon />
            </IconButton>
            <IconButton className="over" aria-label="Try it on the next one" disabled={at >= items.length - 1} onClick={pressed(() => setAt(at + 1))}>
              <NextIcon />
            </IconButton>
          </div>
        )}
      </div>

      <div className={styles.looks} role="radiogroup" aria-label="Look">
        {trip && (
          <Option on={!!value.follow} src={tryUrl(item, trip.look && !whyNot(trip.look, item) ? trip.look : null, true)} onPick={() => onChange({ ...value, follow: true })}>
            Like the trip
          </Option>
        )}
        <Option on={!value.follow && value.id === null} src={tryUrl(item, null, true)} onPick={() => pick(null)}>
          No look
        </Option>
        {ordered.map((l) => (
          <Option key={l.id} on={!value.follow && value.id === l.id} src={tryUrl(item, whyNot(l, item) ? null : l, true)} faint={!!whyNot(l, item)} onPick={() => pick(l.id)}>
            {l.name}
          </Option>
        ))}
      </div>

      {!value.follow && look && (
        <div className={styles.strength}>
          <label>
            <span>Strength</span>
            <input type="range" min={0} max={100} value={value.strength} aria-valuetext={`${value.strength}%`} onChange={(e) => onChange({ id: value.id, strength: Number(e.target.value) })} />
          </label>
          <output>{value.strength}%</output>
          <div className="panel">
            {USUAL.map((n) => (
              <Button key={n} aria-pressed={value.strength === n} onClick={pressed(() => onChange({ id: value.id, strength: n }))}>
                {n}%
              </Button>
            ))}
          </div>
        </div>
      )}
      <p className="muted small">
        {look ? `${whatsLost(items)} Google Photos gets those copies. The originals never change.` : "The copies are made as they are now, without a look."}
        {look && item.kind === "video" && " This is one frame of the video."}
      </p>
      {children}
    </div>
  );
}

function Option({ on, src, faint, onPick, children }: { on: boolean; src: string; faint?: boolean; onPick: () => void; children: ReactNode }) {
  return (
    <button role="radio" aria-checked={on} data-faint={faint || undefined} onClick={pressed(onPick)}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={src} alt="" draggable={false} loading="lazy" />
      <span>{children}</span>
    </button>
  );
}
