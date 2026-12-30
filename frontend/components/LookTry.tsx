"use client";

import { useEffect, useState, type ReactNode } from "react";
import { api, messageOf, type Developed, type Item, type Look } from "@/lib/api";
import { useLit } from "@/lib/lit";
import { byAdobe, isWhole, tryUrl, whatsLost, whyNot } from "@/lib/looks";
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
const FRAME = " This is one frame of the video.";
/** Said instead of what's usual, and shorter, because on a small phone each line is taken from the photo. */
const ADOBE = "Photoshop on your Mac makes these copies, and Google Photos gets them. The originals never change.";
/** So that going through looks or photos quickly only asks Photoshop for the one that's stayed on. */
const SETTLE = 400;

/**
 * Tries looks on a photo. Each look is one picture at full strength over the photo as it is, so the strength changes at once and
 * without asking the Mac. Mixed this way it's within 2 of 255 levels of what the copies get.
 *
 * Photoshop has to make the picture of a Lightroom preset first, once for each photo. Until then there's none, and never the plain photo in its place.
 */
export function LookTry({ items, looks, value, onChange: tell, trip, children }: Props) {
  const [at, setAt] = useState(0);
  const [held, setHeld] = useState(false);
  /** Shows it without the look until pressed again. Holding the photo does the same for as long as it lasts. */
  const [before, setBefore] = useState(false);
  const [ready, setReady] = useState<string>();
  const [failed, setFailed] = useState<string>();
  const onChange = (next: Trying) => {
    setBefore(false);
    tell(next);
  };
  const plain = held || before;
  const item = items[Math.min(at, items.length - 1)];
  const look = value.follow ? trip?.look : looks.find((l) => l.id === value.id);
  const strength = value.follow ? (trip?.strength ?? 100) : value.strength;
  // Only one of the owner's looks has a strength to set here.
  const own = !value.follow && !!look && !isWhole(look);
  const shown = look ? strength : 0;
  const about = `${whatsLost(items)} Google Photos gets those copies. The originals never change.`;
  const reason = look && whyNot(look, item);
  const url = look && !reason ? tryUrl(item, look) : undefined;
  const preset = usePreset(item, look && url && byAdobe(look) ? look : undefined, url);
  const src = preset.wanted && (!preset.made || preset.made.plain) ? undefined : url;
  // The most used come first, as they were when this opened, so nothing moves away from a finger. One that's added since is before them.
  const [first] = useState(() => looks.map((l) => l.id));
  // The ones that can't go on any of these come last.
  const ordered = [...looks].sort((a, b) => first.indexOf(a.id) - first.indexOf(b.id)).sort((a, b) => Number(items.every((m) => whyNot(a, m))) - Number(items.every((m) => whyNot(b, m))));
  const lit = useLit(item.look?.tone);
  const it = item.kind === "video" ? "video" : "photo";
  // Asked for again once Photoshop has made it, which takes another address.
  const small = (l?: Look) => (l && !whyNot(l, item) ? tryUrl(item, l, "small") + (preset.has(tryUrl(item, l)) ? "&made=1" : "") : tryUrl(item, null, "small"));
  const pick = (id: number | null) => onChange({ id, strength: looks.some((l) => l.id === id && isWhole(l)) ? 100 : value.strength || 100 });
  const said = failed && [src, tryUrl(item, null)].includes(failed) ? "This one can't be shown now. If its original is on a drive, connect it and try again." : reason || preset.said || (src && ready !== src ? "Putting the look on" : plain && src ? "Without the look" : "");

  return (
    <div className={styles.try}>
      <div className={styles.stage}>
        <button
          className={styles.picture}
          style={lit}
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
            <img key={src} src={src} alt="" draggable={false} data-testid="look" style={{ opacity: plain || ready !== src ? 0 : strength / 100 }} onLoad={() => setReady(src)} onError={() => setFailed(src)} />
          )}
        </button>
        {said && (
          <p className={`chip ${styles.said}`} role="status">
            {said}
          </p>
        )}
        {preset.error && (
          <Button className={styles.again} onClick={preset.again}>
            Try again
          </Button>
        )}
        {src && (
          <Button className={styles.before} aria-pressed={before} onClick={pressed(() => setBefore(!before))}>
            Before
          </Button>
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
          <Option on={!!value.follow} src={small(trip.look)} plain={tryUrl(item, null, "small")} onPick={() => onChange({ ...value, follow: true })}>
            Like the trip
          </Option>
        )}
        <Option on={(!value.follow || !trip) && value.id === null} src={tryUrl(item, null, "small")} onPick={() => pick(null)}>
          No look
        </Option>
        {ordered.map((l) => (
          <Option key={l.id} on={!value.follow && value.id === l.id} src={small(l)} plain={tryUrl(item, null, "small")} faint={!!whyNot(l, item)} onPick={() => pick(l.id)}>
            {l.name}
          </Option>
        ))}
      </div>

      {/* Always there and as high as it can get, like what's below it, so the photo stays where it is from look to look. */}
      {looks.length > 0 && (
        <div className={styles.strength} data-off={!own || undefined}>
          <label>
            <span>Strength</span>
            <input type="range" min={0} max={100} disabled={!own} value={shown} aria-valuetext={`${shown}%`} onChange={(e) => onChange({ id: value.id, strength: Number(e.target.value) })} />
          </label>
          <output>{shown}%</output>
          <div className="panel">
            {USUAL.map((n) => (
              <Button key={n} disabled={!own} aria-pressed={own && value.strength === n} onClick={pressed(() => onChange({ id: value.id, strength: n }))}>
                {n}%
              </Button>
            ))}
          </div>
        </div>
      )}
      <p className={`muted small ${styles.about}`} data-longest={items.some((m) => m.kind === "video") ? about + FRAME : about}>
        <span>{look ? (byAdobe(look) ? ADOBE : about) + (item.kind === "video" ? FRAME : "") : "The copies are made as they are now, without a look."}</span>
      </p>
      {children}
    </div>
  );
}

/** Has Photoshop put a preset on a photo, unless this page asked before, and says how that's going. */
function usePreset(item: Item, look: Look | undefined, url: string | undefined) {
  const [made, setMade] = useState<Record<string, Developed | { error: string }>>({});
  const found = look && url ? made[url] : undefined;
  const [id, lookId] = [item.id, look?.id];
  useEffect(() => {
    if (!lookId || !url || found) return;
    const timer = setTimeout(
      () =>
        void api<Developed>(`media/${id}/develop`, { look: lookId }, { timeout: 5 * 60_000 })
          .catch((e: unknown) => ({ error: messageOf(e) }))
          .then((answer) => setMade((all) => ({ ...all, [url]: answer }))),
      SETTLE,
    );
    return () => clearTimeout(timer);
  }, [id, lookId, url, found]);
  const error = found && "error" in found ? found.error : "";
  const done = found && !("error" in found) ? found : undefined;
  return {
    wanted: !!look,
    made: done,
    error,
    has: (address: string) => !!made[address] && !("error" in made[address]),
    said: !look
      ? ""
      : error || (!done ? "Photoshop is putting it on. The first time takes a few seconds" : done.plain ? "No person was found. This look works around one, so the photo stays as it is" : done.person === false ? "No person was found, so only the rest of this look is on" : ""),
    again: () => setMade((all) => Object.fromEntries(Object.entries(all).filter(([k]) => k !== url))),
  };
}

/** `plain` shows when there's no picture with the look yet. */
function Option({ on, src, plain, faint, onPick, children }: { on: boolean; src: string; plain?: string; faint?: boolean; onPick: () => void; children: ReactNode }) {
  const [missing, setMissing] = useState<string>();
  return (
    <button role="radio" aria-checked={on} data-faint={faint || undefined} onClick={pressed(onPick)}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={missing === src && plain ? plain : src} alt="" draggable={false} loading="lazy" onError={() => setMissing(src)} />
      <span>{children}</span>
    </button>
  );
}
