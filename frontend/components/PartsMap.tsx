"use client";

import { useState } from "react";
import { fileUrl, type MapAnswer, type MapPin, type TripPart } from "@/lib/api";
import { count, inWords } from "@/lib/format";
import { Dialog } from "./Dialog";
import { NextIcon } from "./Icons";
import { TripMap } from "./TripMap";
import { Button } from "./ui";
import styles from "./PartsMap.module.css";

type Props = { trip: number; parts: TripPart[]; nameOf: (part: TripPart) => string; onOpen: (part: TripPart) => void };

/** Where each part of the trip was. Pins in one spot are one, and pressing it looks closer. */
export function PartsMap({ trip, parts, nameOf, onOpen }: Props) {
  const [only, setOnly] = useState<number[]>([]);
  const [here, setHere] = useState<TripPart[]>();
  const of = (ids: number[]) => ids.flatMap((id) => parts.find((p) => p.id === id) ?? []);
  // A part that's gone doesn't leave a map of nothing.
  const close = of(only).length ? only : [];

  function press(ids: number[]) {
    const [first, ...rest] = of(ids);
    if (!first) return;
    if (!rest.length) onOpen(first);
    // They're in the same place, so going closer wouldn't tell them apart.
    else if (close.length && ids.length === close.length) setHere([first, ...rest]);
    else setOnly(ids);
  }

  const pin = (p: MapPin) => {
    const there = of(p.parts);
    if (!there.length) return null;
    const names = there.map(nameOf).join(", ");
    return (
      <button className={styles.pin} data-lent={p.lent === p.count || undefined} onClick={() => press(p.parts)} aria-label={there.length > 1 ? `${there.length} parts: ${names}` : `${names} on the map`} title={names}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={fileUrl(there[0].photos[0], "thumb")} alt="" draggable={false} />
        {there.length > 1 && <span>{there.length}</span>}
      </button>
    );
  };
  const notes = ({ pins, nowhere = [], outside }: MapAnswer) => {
    const lost = of(nowhere).filter((p) => p.name);
    const unnamed = nowhere.length - lost.length;
    return (
      <>
        {pins.some((p) => p.lent === p.count) && <p className="muted small">A dashed edge means none of the photos say where it was, so it&apos;s where another one was around the same time.</p>}
        {nowhere.length > 0 && <p className="muted small">Not on the map, because nothing says where: {inWords([...lost.map((p) => p.name), ...(unnamed ? [count(unnamed, "part without a name", "parts without a name")] : [])])}.</p>}
        {!!outside && <p className="muted small">{count(outside, "part is", "parts are")} too far away to fit on this map.</p>}
      </>
    );
  };
  return (
    <div className={styles.whole}>
      <TripMap key={close.join()} trip={trip} ask={close.length ? `only=${close.join()}` : ""} version={parts.map((p) => `${p.id}:${p.count}`).join()} label="Map of the parts" pin={pin}>
        {notes}
      </TripMap>
      {close.length > 0 && <Button onClick={() => setOnly([])}>Show the whole trip</Button>}
      {here && (
        <Dialog title="In the same place" onClose={() => setHere(undefined)}>
          <ul className={`list ${styles.here}`}>
            {here.map((p) => (
              <li key={p.id}>
                <button
                  onClick={() => {
                    setHere(undefined);
                    onOpen(p);
                  }}
                >
                  {nameOf(p)}
                  <NextIcon />
                </button>
              </li>
            ))}
          </ul>
          <div className="dialog-actions">
            <Button data-autofocus onClick={() => setHere(undefined)}>
              Done
            </Button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
