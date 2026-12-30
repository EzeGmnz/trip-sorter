"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSession } from "@/components/App";
import { Dialog } from "@/components/Dialog";
import { BackIcon, NextIcon } from "@/components/Icons";
import { Page } from "@/components/Page";
import { ItemPicture, Picture } from "@/components/Photo";
import { ErrorNote, Loading } from "@/components/States";
import { Button, IconButton, Message, Segmented } from "@/components/ui";
import { api, type ApiError, type Item, type Trip } from "@/lib/api";
import { apart, between, cameraName, daysOf, later, nearest, preview, saidAt, type Camera, type ClocksAnswer } from "@/lib/clock";
import { behind, clock, count, number, shortDay } from "@/lib/format";
import { useClocks, useMedia, useTrip, useTripId } from "@/lib/hooks";
import { photoName } from "@/lib/media";
import { sourceAt } from "@/lib/picture";
import { say } from "@/lib/say";
import styles from "./clock.module.css";

type Way = "photos" | "zone" | "hand";
type Which = "all" | "since" | "until";
const WAYS: { value: Way; label: string }[] = [
  { value: "photos", label: "Two photos" },
  { value: "zone", label: "Time zone" },
  { value: "hand", label: "By hand" },
];
const WHICH: { value: Which; label: string }[] = [
  { value: "all", label: "All of them" },
  { value: "since", label: "From a day on" },
  { value: "until", label: "Up to a day" },
];
const HOUR = 3600;
const DAY = 24 * HOUR;
const takenAt = (m: Item) => m.taken!;

/** "Thu 30 Apr 23:30", with the year when that's another one than what it's compared with. */
const moment = (at: string, other = at) => `${shortDay(at.slice(0, 10), true)}${at.slice(0, 4) === other.slice(0, 4) ? "" : ` ${at.slice(0, 4)}`} ${clock(at)}`;

export default function ClockPage() {
  const id = useTripId();
  const { owner } = useSession();
  const { trip } = useTrip(id);
  const { items, error: mediaError, reload } = useMedia(id);
  const photo = Number(useSearchParams().get("photo")) || undefined;
  const [answer, setAnswer] = useState<ClocksAnswer>();
  const [error, setError] = useState<ApiError>();
  // Only until this page is opened from another photo.
  const [picked, setPicked] = useState<{ from?: number; camera: number }>();
  const load = useCallback(() => {
    if (owner) void api<ClocksAnswer>(`trips/${id}/clocks`, undefined, { timeout: 120000 }).then(setAnswer, setError);
  }, [id, owner]);
  // Not again when the window gets the focus back, or what's being filled in would start over.
  useEffect(load, [load]);

  const back = photo ? { href: `/trips/${id}/grid?photo=${photo}`, label: "photo" } : { href: `/trips/${id}`, label: "trip" };
  const failed = error ?? (items ? undefined : mediaError);
  if (!owner)
    return (
      <Page title="Camera clock" back={back}>
        <p>Only the trip owner can put a camera&apos;s clock right.</p>
      </Page>
    );
  if (failed || !answer || !items || !trip)
    return (
      <Page title="Camera clock" back={back} color={trip?.color}>
        {failed ? <ErrorNote error={failed} retry={() => {
              setError(undefined);
              load();
              void reload();
            }} /> : <Loading label="Looking at the cameras" />}
      </Page>
    );

  const { cameras } = answer;
  const camera = cameras.find((c) => c.ids.includes((picked?.from === photo ? picked?.camera : photo) ?? photo ?? -1)) ?? cameras.find((c) => c.hint) ?? cameras.find((c) => c.seconds) ?? cameras[0];
  return (
    <Page title="Camera clock" back={back} color={trip.color}>
      <div className={styles.page}>
        <p>If a camera had the wrong time, its photos end up in the wrong place between the others. Say how far off it was, and they move to where they belong.</p>
        {!camera && <p className="muted">No photo or video here says when it was taken.</p>}
        {cameras.length > 1 && (
          <section aria-labelledby="which">
            <h2 id="which">Which camera?</h2>
            <div className="list" role="radiogroup" aria-labelledby="which">
              {cameras.map((c) => (
                <button key={c.photo} className={styles.camera} role="radio" aria-checked={c === camera} onClick={() => setPicked({ from: photo, camera: c.photo })}>
                  <span className={styles.dot} />
                  <span>
                    <strong>{cameraName(c)}</strong>
                    <span className="muted small">{[count(c.ids.length, "item"), stateOf(c)].filter(Boolean).join(", ")}</span>
                  </span>
                </button>
              ))}
            </div>
          </section>
        )}
        {camera && (
          <Editor
            key={`${camera.photo} ${photo}`} trip={trip} camera={camera} items={items} photo={photo && camera.ids.includes(photo) ? photo : undefined} onSaved={(next) => {
              // What it was chosen by, like a hint, can be gone now.
              setPicked({ from: photo, camera: camera.photo });
              setAnswer(next);
            }}
          />
        )}
      </div>
    </Page>
  );
}

/** What was said about a clock, or how it looks. */
function stateOf({ seconds, since, until, hint }: Camera) {
  if (seconds) return `${apart(seconds)}${since ? ` from ${shortDay(since)}` : until ? ` until ${shortDay(until)}` : ""}`;
  if (seconds === 0) return "its clock was right";
  return hint && (hint.seconds === null ? "its date looks wrong" : `looks ${behind(Math.round(hint.seconds / 60))}`);
}

type EditorProps = { trip: Trip; camera: Camera; items: Item[]; /** Where the owner came from. */ photo?: number; onSaved: (answer: ClocksAnswer) => void };

function Editor({ trip, camera, items, photo, onSaved }: EditorProps) {
  const { change, busy } = useClocks(trip.id);
  const [own, others] = useMemo(() => {
    const ids = new Set(camera.ids);
    const timed = items.filter((m) => m.taken && !m.error);
    return [timed.filter((m) => ids.has(m.id)), timed.filter((m) => !ids.has(m.id))];
  }, [items, camera.ids]);
  const [way, setWay] = useState<Way>(others.length ? "photos" : "hand");
  const [size, setSize] = useState(Math.abs(camera.seconds ?? 0));
  const [earlier, setEarlier] = useState((camera.seconds ?? 0) < 0);
  const [which, setWhich] = useState<Which>(camera.since ? "since" : camera.until ? "until" : "all");
  const [day, setDay] = useState(camera.since ?? camera.until ?? "");
  const [pair, setPair] = useState<{ own?: number; other?: number }>({ own: photo });
  const [choosing, setChoosing] = useState<"own" | "other">();

  const seconds = earlier ? -size : size;
  const since = which === "since" ? day || null : null;
  const until = which === "until" ? day || null : null;
  const set = (to: number) => {
    setSize(Math.abs(to));
    if (to) setEarlier(to < 0);
  };
  const pairUp = (next: typeof pair) => {
    setPair(next);
    const [a, b] = [own.find((m) => m.id === next.own), others.find((m) => m.id === next.other)];
    if (a && b) set(between(a, b));
  };
  const plan = useMemo(() => preview(own, others, { seconds, since, until }, way === "photos" ? pair.own : undefined), [own, others, seconds, since, until, way, pair.own]);
  if (!plan) return <Loading label="Loading photos" />;

  const save = async (to: number | null) => {
    const saved = await change({ photo: camera.photo, seconds: to, since: to ? since : null, until: to ? until : null });
    if (!saved) return;
    if (to === null || to === 0) set(0);
    say(saved.moved ? `${count(saved.moved, "item")} moved to the right time` : "Saved");
    onSaved(saved);
  };
  const hint = camera.seconds === null ? camera.hint : null;
  const some = which !== "all";
  const asSaved = seconds === (camera.seconds ?? 0) && (!seconds || (since === camera.since && until === camera.until));
  const fromGoogle = own.some((m) => trip.sources.find((s) => s.id === m.source && (s.kind === "google" || s.kind === "takeout")));
  const inFolders = own.filter((m) => m.made && (m.made[0] === "album" || m.made[0] === "share") && (m.made[4] ?? 0) !== m.shift).length;
  return (
    <>
      {hint && (
        <Message
          actions={
            <>
              {!!hint.seconds && (
                <Button disabled={busy} onClick={() => set(hint.seconds!)}>
                  Try {apart(hint.seconds)}
                </Button>
              )}
              <Button disabled={busy} onClick={() => void save(0)}>
                It was right
              </Button>
            </>
          }
        >
          <p>
            {hint.seconds === null
              ? `${cameraName(camera)} has a date far from all other photos, so its clock was probably never set.`
              : `${cameraName(camera)} looks ${behind(Math.round(hint.seconds / 60))}, going by the other photos.`}
          </p>
        </Message>
      )}

      <section aria-labelledby="how">
        <h2 id="how">How far off was it?</h2>
        <div className={styles.how}>
          {others.length > 0 && <Segmented label="How to say it" options={WAYS} value={way} onChange={setWay} />}
          {way === "photos" && (
            <>
              <p className="muted small">Choose one photo of each that were taken at the same moment, like the same wave or the same clock on a wall.</p>
              <div className={styles.pair}>
                <Side
                  title="This camera"
                  items={own}
                  picked={pair.own}
                  timeOf={saidAt}
                  onPick={(m) => pairUp({ ...pair, own: m })}
                  onChoose={() => setChoosing("own")}
                />
                <Side title="Another camera" items={others} picked={pair.other} timeOf={takenAt} onPick={(m) => pairUp({ ...pair, other: m })} onChoose={() => setChoosing("other")} />
              </div>
            </>
          )}
          {way === "zone" && (
            <>
              <p className="muted small">For a camera that still had the time of home, or of the trip before.</p>
              <div className={styles.zone}>
                <Button aria-label="One hour earlier" onClick={() => set(Math.ceil(seconds / HOUR) * HOUR - HOUR)}>
                  −
                </Button>
                <p role="status">{apart(Math.trunc(seconds / HOUR) * HOUR) || "0 h"}</p>
                <Button aria-label="One hour later" onClick={() => set(Math.floor(seconds / HOUR) * HOUR + HOUR)}>
                  +
                </Button>
              </div>
            </>
          )}
          {way === "hand" && (
            <>
              <div className={styles.hand}>
                {(
                  [
                    ["Days", DAY, 36500],
                    ["Hours", HOUR, 23],
                    ["Minutes", 60, 59],
                  ] as const
                ).map(([name, unit, most]) => {
                  const value = Math.floor(size / unit) % (most + 1);
                  return (
                    <label key={name} className="field">
                      {name}
                      <input
                        className="input"
                        type="text"
                        inputMode="numeric"
                        autoComplete="off"
                        value={value || ""}
                        placeholder="0"
                        onChange={(e) => setSize(size + (Math.min(most, Number(e.target.value.replace(/\D/g, ""))) - value) * unit)}
                      />
                    </label>
                  );
                })}
              </div>
              <Segmented
                label="Which way"
                options={[
                  { value: "later", label: "It was behind" },
                  { value: "earlier", label: "It was ahead" },
                ]}
                value={earlier ? "earlier" : "later"}
                onChange={(to) => setEarlier(to === "earlier")}
              />
            </>
          )}
        </div>
      </section>

      <section aria-labelledby="these">
        <h2 id="these">Which photos?</h2>
        <div className={styles.how}>
          <Segmented
            label="Which photos"
            options={WHICH}
            value={which}
            onChange={(to) => {
              setWhich(to);
              if (!day) setDay(daysOf(own, saidAt).at(to === "since" ? 0 : -1)![0]);
            }}
          />
          {some && (
            <label className="field">
              The day the camera says
              <input className="input" type="date" value={day} max="9999-12-31" onChange={(e) => setDay(e.target.value)} />
            </label>
          )}
        </div>
      </section>

      <section aria-labelledby="then" className={styles.then}>
        <h2 id="then">{asSaved ? "How it is now" : "What changes"}</h2>
        <p role="status">
          {seconds
            ? `${plan.moved || asSaved ? "" : "No photo changes. "}They were taken ${apart(seconds)} than the camera says.`
            : camera.seconds
              ? "They go back to the time the camera says."
              : "The photos have the time the camera says."}
        </p>
        {plan.moved > 0 && (
          <dl className={styles.ends}>
            {[plan.first, plan.last].slice(0, plan.moved === 1 ? 1 : 2).map(({ item, was, now }, n) => (
              <div key={n}>
                <Picture {...sourceAt(item, "64px")} alt="" />
                <dt>{plan.moved === 1 ? "The only one" : n ? "Last" : "First"}</dt>
                <dd>
                  <span className="muted">{moment(was, now)}</span>
                  <span className="visually-hidden"> becomes </span>
                  <strong>{moment(now, was)}</strong>
                </dd>
              </div>
            ))}
          </dl>
        )}
        {others.length > 0 && (
          <>
            <ol className={styles.near} aria-label="How they follow each other">
              {plan.near.map(({ item, at, own: its }) => (
                <li key={item.id} data-own={its || undefined}>
                  <Picture {...sourceAt(item, "120px")} alt={its ? "This camera" : "Another camera"} />
                  <span>{clock(at)}</span>
                </li>
              ))}
            </ol>
            <p className="muted small">
              The ones with a white edge are from this camera.
              {plan.shared[0] !== plan.shared[1] && ` ${number(plan.shared[1])} of its ${number(own.length)} would fall on a day with photos from another one, ${number(plan.shared[0])} do now.`}
            </p>
          </>
        )}
        <div className="actions">
          <Button kind="primary" disabled={busy || asSaved || (some && !day)} onClick={() => void save(seconds || null)}>
            {asSaved ? (seconds ? "Saved" : "Nothing to change") : plan.moved ? `Change ${count(plan.moved, "item")}` : "Save"}
          </Button>
          {camera.seconds !== null && (
            <Button disabled={busy} onClick={() => void save(null)}>
              {camera.seconds ? "Use the camera's time again" : "Forget that it was right"}
            </Button>
          )}
        </div>
      </section>

      <div className={`muted small ${styles.notes}`}>
        <p>The originals stay exactly as they are, and so do your choices. You can change this or take it off at any time, and photos you add later from this camera get it too.</p>
        {trip.finished && (inFolders > 0 || !asSaved) && (
          <p>
            {inFolders > 0 ? `${count(inFolders, "copy", "copies")} in the folders still ${inFolders === 1 ? "has" : "have"} the old time. ` : "The copies in the folders get a new time when you finish again. "}
            <Link href={`/trips/${trip.id}/finish`}>{inFolders > 0 ? "Finish again" : "Go to Finish"}</Link>
          </p>
        )}
        {trip.album_url && (inFolders > 0 || !asSaved) && <p>What&apos;s in the album in Google Photos is uploaded again with the new time. The first upload stays in your library there until you delete it, because no app can.</p>}
        {fromGoogle && (seconds !== 0 || !asSaved) && <p>Photos that came from Google Photos keep their time there. Only Google Photos can change that.</p>}
      </div>

      {choosing && (
        <Choose
          title={choosing === "own" ? "A photo of this camera" : "One from the same moment"}
          items={choosing === "own" ? own : others}
          timeOf={choosing === "own" ? saidAt : takenAt}
          near={nearOf(choosing, pair, own, others, seconds)}
          onPick={(m) => {
            pairUp({ ...pair, [choosing]: m });
            setChoosing(undefined);
          }}
          onClose={() => setChoosing(undefined)}
        />
      )}
    </>
  );
}

/** Where to start looking: at what's picked already, or else at what's nearest to the other one. */
function nearOf(side: "own" | "other", pair: { own?: number; other?: number }, own: Item[], others: Item[], seconds: number) {
  if (pair[side]) return pair[side];
  if (side === "own") return own[0].id;
  const from = own.find((m) => m.id === pair.own) ?? own[0];
  return nearest(others, later(saidAt(from), seconds))?.id;
}

type SideProps = { title: string; items: Item[]; picked?: number; timeOf: (m: Item) => string; onPick: (id: number) => void; onChoose: () => void };

/** One of the two photos, with the ones next to it a press away. */
function Side({ title, items, picked, timeOf, onPick, onChoose }: SideProps) {
  const at = items.findIndex((m) => m.id === picked);
  const item = items[at];
  return (
    <figure className={styles.side} data-ground="surface">
      <button onClick={onChoose} aria-label={item ? `${title}, ${moment(timeOf(item))}. Choose another photo` : `${title}. Choose a photo`}>
        {item ? <ItemPicture item={item} name="view" alt="" /> : <span>Choose a photo</span>}
      </button>
      <figcaption>
        <span className="muted small">{title}</span>
        <strong>{item ? moment(timeOf(item)) : "No photo yet"}</strong>
      </figcaption>
      {item && (
        <div className="panel">
          <IconButton aria-label={`${title}, the one before`} disabled={at <= 0} onClick={() => onPick(items[at - 1].id)}>
            <BackIcon />
          </IconButton>
          <IconButton aria-label={`${title}, the one after`} disabled={at >= items.length - 1} onClick={() => onPick(items[at + 1].id)}>
            <NextIcon />
          </IconButton>
        </div>
      )}
    </figure>
  );
}

type ChooseProps = { title: string; items: Item[]; timeOf: (m: Item) => string; near?: number; onPick: (id: number) => void; onClose: () => void };

/** A day at a time, because a trip can have thousands. */
function Choose({ title, items, timeOf, near, onPick, onClose }: ChooseProps) {
  const days = useMemo(() => daysOf(items, timeOf), [items, timeOf]);
  const [day, setDay] = useState(() => days.find(([, all]) => all.some((m) => m.id === near))?.[0] ?? days[0][0]);
  const shown = days.find(([d]) => d === day)?.[1] ?? [];
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    list.current?.querySelector("[aria-pressed=true]")?.scrollIntoView({ block: "center" });
  }, []);
  return (
    <Dialog title={title} onClose={onClose}>
      <label className="field">
        Day
        <select className="input" value={day} onChange={(e) => setDay(e.target.value)}>
          {days.map(([d, all]) => (
            <option key={d} value={d}>
              {shortDay(d, true)} {d.slice(0, 4)}, {count(all.length, "item")}
            </option>
          ))}
        </select>
      </label>
      <ul ref={list} className={styles.choose}>
        {shown.map((m) => (
          <li key={m.id}>
            <button aria-pressed={m.id === near} aria-label={`${photoName(m, undefined, false)}, ${clock(timeOf(m))}`} onClick={() => onPick(m.id)}>
              <ItemPicture item={m} name="thumb" alt="" lazy />
              <span>{clock(timeOf(m))}</span>
            </button>
          </li>
        ))}
      </ul>
      <div className="dialog-actions">
        <Button onClick={onClose}>Cancel</Button>
      </div>
    </Dialog>
  );
}
