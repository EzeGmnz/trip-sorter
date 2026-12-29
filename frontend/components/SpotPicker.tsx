"use client";

import { useEffect, useRef, useState, type PointerEvent } from "react";
import { api, type JourneyPlace, type Town } from "@/lib/api";
import { useAction, useSize } from "@/lib/hooks";
import { Dialog } from "./Dialog";
import { LargerIcon, SmallerIcon } from "./Icons";
import { Button, IconButton } from "./ui";
import styles from "./SpotPicker.module.css";

const SQUARE = 256;
const CLOSEST = 13;
type View = { x: number; y: number; z: number };

const held = (v: View): View => ({ x: ((v.x % 1) + 1) % 1, y: Math.min(0.98, Math.max(0.02, v.y)), z: Math.min(CLOSEST, Math.max(1, v.z)) });

/** The squares of the map that show, and where. */
function squaresOf({ x, y, z }: View, w: number, h: number) {
  const n = 2 ** z;
  const [left, top] = [x * n - w / 2 / SQUARE, y * n - h / 2 / SQUARE];
  const out: { key: string; at: [number, number, number]; left: number; top: number }[] = [];
  for (let j = Math.max(0, Math.floor(top)); j < Math.min(n, top + h / SQUARE); j++)
    for (let i = Math.floor(left); i < left + w / SQUARE; i++) out.push({ key: `${z}/${i}/${j}`, at: [z, ((i % n) + n) % n, j], left: (i - left) * SQUARE, top: (j - top) * SQUARE });
  return out;
}

/** Says where a place was: by the name of a town, or by moving the map under a pin that stays. */
export function SpotPicker({ trip, place, onClose, onPick }: { trip: number; place: JourneyPlace; onClose: () => void; onPick: (spot: [number, number]) => void }) {
  const { busy, run } = useAction();
  const [name, setName] = useState(place.name);
  const [towns, setTowns] = useState<Town[]>();
  const [view, setView] = useState<View>();

  const search = () =>
    run(async () => {
      const { towns } = await api<{ towns: Town[] }>(`trips/${trip}/journey`, { action: "search", name }, { timeout: 120000 });
      setTowns(towns);
      if (towns[0]) setView({ x: towns[0].at[0], y: towns[0].at[1], z: 9 });
    });

  return (
    <Dialog title={`Where was ${place.name}?`} onClose={onClose}>
      <form
        className={styles.search}
        onSubmit={(e) => {
          e.preventDefault();
          void search();
        }}
      >
        <input className="input" value={name} onChange={(e) => setName(e.target.value)} aria-label="Town or city" placeholder="Town or city" maxLength={80} autoComplete="off" />
        <Button kind={view ? "plain" : "primary"} disabled={busy || name.trim().length < 2}>
          {busy ? "Looking" : "Find"}
        </Button>
      </form>
      {!towns && <p className="muted small">The first time, this Mac fetches a list of all towns from GeoNames (14 MB). It looks in there, so nobody hears the name. The map around it comes from Protomaps and Amazon.</p>}
      {towns && !towns.length && <p role="status">No town has that name. Try one nearby, then move the map.</p>}
      {towns && towns.length > 1 && (
        <ul className={styles.towns} aria-label="Towns with that name">
          {towns.map((t) => (
            <li key={t.at.join()}>
              <Button type="button" onClick={() => setView({ x: t.at[0], y: t.at[1], z: 9 })}>
                {t.name}, {t.country}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {view && <PinMap trip={trip} view={view} onMove={setView} />}
      <div className="dialog-actions">
        <Button type="button" onClick={onClose}>
          Cancel
        </Button>
        <Button type="button" kind="primary" disabled={!view} onClick={() => view && onPick([view.x, view.y])}>
          Put it here
        </Button>
      </div>
    </Dialog>
  );
}

/** A map that moves under a pin. The Mac fetches what shows, in areas of at least 15 km. */
function PinMap({ trip, view, onMove }: { trip: number; view: View; onMove: (view: View) => void }) {
  const [ready, setReady] = useState<ReadonlySet<string>>(new Set());
  const [missing, setMissing] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const { w, h } = useSize(ref);
  const drag = useRef<[number, number] | null>(null);
  const shown = w ? squaresOf(view, w, h) : [];
  const wanted = JSON.stringify(shown.map((s) => s.at));

  // Waits until the map stays still, so moving across it doesn't ask for everything on the way.
  useEffect(() => {
    const squares = (JSON.parse(wanted) as [number, number, number][]).filter((s) => !ready.has(s.join("/")));
    if (!squares.length) return;
    let current = true;
    const timer = setTimeout(() => {
      api(`trips/${trip}/journey`, { action: "squares", squares }, { timeout: 120000 }).then(
        () => {
          if (!current) return;
          setMissing(false);
          setReady((r) => new Set([...r, ...squares.map((s) => s.join("/"))]));
        },
        () => current && setMissing(true),
      );
    }, 300);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [trip, wanted, ready]);

  const move = (e: PointerEvent) => {
    if (!drag.current) return;
    const [x, y] = [e.clientX - drag.current[0], e.clientY - drag.current[1]];
    drag.current = [e.clientX, e.clientY];
    const all = SQUARE * 2 ** view.z;
    onMove(held({ ...view, x: view.x - x / all, y: view.y - y / all }));
  };
  const zoom = (by: number) => onMove(held({ ...view, z: view.z + by }));

  return (
    <>
          <div
            ref={ref}
            className={styles.map}
            role="group"
            aria-label="Map. Move it until the pin is on the place"
            tabIndex={0}
            onPointerDown={(e) => {
              e.currentTarget.setPointerCapture(e.pointerId);
              drag.current = [e.clientX, e.clientY];
            }}
            onPointerMove={move}
            onPointerUp={() => (drag.current = null)}
            onPointerCancel={() => (drag.current = null)}
            onKeyDown={(e) => {
              const step = 24 / (SQUARE * 2 ** view.z);
              const [x, y] = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key] ?? [0, 0];
              if (!x && !y) return;
              e.preventDefault();
              onMove(held({ ...view, x: view.x + x * step, y: view.y + y * step }));
            }}
          >
            {shown.map((s) => ready.has(s.at.join("/")) && (
              // eslint-disable-next-line @next/next/no-img-element
              <img key={s.key} src={`/api/trips/${trip}/journey/square/${s.at.join("/")}`} alt="" draggable={false} style={{ left: s.left, top: s.top }} />
            ))}
            <span className={styles.pin} />
            <span className={styles.credit}>OpenStreetMap</span>
          </div>
          <div className={styles.under}>
            <p className="muted small" role="status">
              {missing ? "The map couldn't be fetched. Check the connection and move the map to try again." : "Move the map until the pin is on the place."}
            </p>
            <IconButton type="button" aria-label="Zoom out" onClick={() => zoom(-1)}>
              <SmallerIcon />
            </IconButton>
            <IconButton type="button" aria-label="Zoom in" onClick={() => zoom(1)}>
              <LargerIcon />
            </IconButton>
          </div>
        </>
  );
}
