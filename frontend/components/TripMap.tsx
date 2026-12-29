"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, type ApiError, type MapAnswer, type MapPin } from "@/lib/api";
import { useSize } from "@/lib/hooks";
import { ErrorNote, Loading } from "./States";
import styles from "./TripMap.module.css";

type Props = {
  trip: number;
  /** What to show, like "part=3" or "photo=8". Nothing is every part. */
  ask?: string;
  /** Changes when the parts did, so the map is asked for again. */
  version?: string;
  label: string;
  pin: (pin: MapPin) => ReactNode;
  /** What the map says besides its pins. */
  children?: (answer: MapAnswer) => ReactNode;
};

/** A map the Mac drew, with pins on top. The browser never hears where anything is, only where it is on the picture. */
export function TripMap({ trip, ask = "", version = "", label, pin, children }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const { w } = useSize(ref);
  // The picture scales with small changes, so making a window wider doesn't ask Apple again at every step.
  const [wide, setWide] = useState(0);
  if (w && Math.abs(w - wide) > wide / 4) setWide(w);
  const [shown, setShown] = useState<{ answer?: MapAnswer; error?: ApiError }>({});
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!wide) return;
    let current = true;
    api<MapAnswer>(`trips/${trip}/map?wide=${wide}${ask && `&${ask}`}`, undefined, { timeout: 60000 }).then(
      (answer) => current && setShown({ answer }),
      (error) => current && setShown({ error }),
    );
    return () => {
      current = false;
    };
  }, [trip, ask, version, wide, attempt]);

  const { answer, error } = shown;
  const map = answer?.map;
  return (
    <div className={styles.whole} ref={ref}>
      {!answer && (
        <div className={styles.waiting}>
          {error ? (
            <ErrorNote
              error={error}
              retry={() => {
                setShown({});
                setAttempt(attempt + 1);
              }}
            />
          ) : (
            <Loading label="Drawing the map" />
          )}
        </div>
      )}
      {map && (
        <div className={styles.map} role="group" aria-label={label} style={{ aspectRatio: `${map.w} / ${map.h}` }}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={`/api/trips/${trip}/map/${map.key}`} alt="" draggable={false} />
          {answer.pins.map((p) => (
            <div key={`${p.x} ${p.y}`} className={styles.pin} style={{ left: `${(p.x / map.w) * 100}%`, top: `${(p.y / map.h) * 100}%` }}>
              {pin(p)}
            </div>
          ))}
        </div>
      )}
      {map && <p className="muted small">Map from Apple, which was asked for this area. It gets no photos.</p>}
      {answer && children?.(answer)}
    </div>
  );
}

/** Where photos were. A ring marks a place borrowed from a photo taken around the same time, with a dot in it if others really were there. */
export const Dot = ({ pin }: { pin: MapPin }) => <span className={styles.dot} data-lent={pin.lent === pin.count ? "all" : pin.lent ? "some" : undefined} data-many={pin.count > 9 || undefined} />;
