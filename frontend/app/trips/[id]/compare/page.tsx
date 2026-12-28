"use client";

import Link from "next/link";
import { useLayoutEffect, useState } from "react";
import { useSession } from "@/components/App";
import { pressed, release } from "@/components/ChoiceBar";
import { CheckIcon, RotateIcon, UndoIcon, ZoomIcon } from "@/components/Icons";
import { Page } from "@/components/Page";
import { nextZoom, Shot } from "@/components/Photo";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { makePairs, settle, type Outcome } from "@/lib/compare";
import { clock, number } from "@/lib/format";
import { hasModifier, isUndo, useKeys, useMedia, useTripId, useTurn } from "@/lib/hooks";
import { ownVote } from "@/lib/media";
import { isZoomed, WHOLE } from "@/lib/zoom";
import styles from "./compare.module.css";

const KEYS: Record<string, Outcome> = { ArrowLeft: "first", ArrowRight: "second", ArrowUp: "both", ArrowDown: "neither" };

export default function ComparePage() {
  const id = useTripId();
  const { me } = useSession();
  const { items, byId, error, reload, voteAll } = useMedia(id);
  const { turn } = useTurn(id, null);
  const [pairs, setPairs] = useState<number[][]>();
  const [at, setAt] = useState(0);
  const [view, setView] = useState(WHOLE);

  const start = () => {
    setPairs(makePairs((items ?? []).filter((m) => !m.error && ownVote(m, me.id) === "maybe")));
    setAt(0);
  };
  useLayoutEffect(() => () => setPairs(undefined), []);
  if (items && !pairs) start();

  const pair = pairs?.[at]?.flatMap((mediaId) => byId.get(mediaId) ?? []);

  const alone = pair?.length === 1;

  function go(to: number) {
    setAt(to);
    setView(WHOLE);
  }

  function decide(outcome: Outcome) {
    if (!pair) return;
    voteAll(
      settle(
        pair.map((m) => m.id),
        outcome,
      ),
    );
    go(at + 1);
  }

  function undo() {
    if (!pairs || at === 0) return;
    // One that was skipped, or changed again elsewhere, has nothing to put back.
    voteAll(pairs[at - 1].filter((mediaId) => ownVote(byId.get(mediaId)!, me.id) !== "maybe").map((mediaId) => ({ id: mediaId, choice: "maybe" })));
    go(at - 1);
  }

  /** The one under the pointer or reached with Tab, or the only one. */
  function turnThis() {
    const figure = document.querySelector<HTMLElement>("figure[data-shot]:hover, figure[data-shot]:focus-within");
    const mediaId = alone ? pair[0].id : Number(figure?.dataset.shot);
    if (mediaId && byId.get(mediaId)?.kind === "photo") void turn([mediaId], 1);
  }

  const zoomed = isZoomed(view);
  const zoom = () => setView(nextZoom(view));

  useKeys((e) => {
    if (isUndo(e)) undo();
    else if (hasModifier(e) || e.repeat) return;
    else if (KEYS[e.key]) decide(alone ? (e.key === "ArrowRight" || e.key === "ArrowUp" ? "first" : "neither") : KEYS[e.key]);
    else if (e.key === " ") zoom();
    else if (e.key.toLowerCase() === "r") turnThis();
    else if (e.key === "Escape") setView(WHOLE);
    else return;
    e.preventDefault();
  });

  const left = items?.filter((m) => !m.error && ownVote(m, me.id) === "maybe").length ?? 0;
  const undoButton = (
    <button className="icon" onClick={undo} disabled={at === 0} aria-label="Undo" aria-keyshortcuts="z">
      <UndoIcon />
    </button>
  );

  return (
    <Page title="Compare" back={{ href: `/trips/${id}`, label: "trip" }} wide>
      {!items && (error ? <ErrorNote error={error} retry={reload} /> : <Loading label="Loading photos" />)}
      {pairs && !pair?.length && (
        <Empty title={pairs.length ? "That was the last pair" : "Nothing to compare"}>
          <p className="muted">{pairs.length ? "Your picks are in the album." : "Mark photos as Not sure while sorting, then settle them here two at a time."}</p>
          <div className="actions">
            {at > 0 && (
              <button className="button" onClick={undo}>
                Undo the last pair
              </button>
            )}
            {left > 0 && (
              <button className="button" onClick={start}>
                Go through the {number(left)} left
              </button>
            )}
            <Link className="button primary" href={`/trips/${id}`}>
              Back to trip
            </Link>
          </div>
        </Empty>
      )}
      {pairs && !!pair?.length && (
        <div className={styles.compare}>
          <p className={styles.help}>
            <span>{alone ? "One left on its own. Does it go in the album?" : "Pick one. The other is a No."}</span>
            <span className={styles.place}>
              <span className="muted">
                {number(at + 1)} of {number(pairs.length)}
              </span>
              <button className="text-button" onClick={pressed(() => go(at + 1))}>
                Skip
              </button>
            </span>
          </p>
          <div className={alone ? `${styles.pair} ${styles.alone}` : styles.pair}>
            {pair.map((item, i) => (
              <figure key={item.id} data-shot={item.id}>
                <div className={styles.photo}>
                  <Shot item={item} like={pair[0]} view={view} onView={setView} onTap={zoom} />
                </div>
                <figcaption>
                  <button
                    className="button"
                    onClick={(e) => {
                      release(e);
                      decide(i ? "second" : "first");
                    }}
                  >
                    <CheckIcon />
                    {alone ? "Album" : "Pick this one"}
                  </button>
                  <span className="muted">
                    {item.kind === "video" && "Video, "}
                    {clock(item.taken)}
                  </span>
                  {item.kind === "photo" && (
                    <button className="icon" aria-label={`Turn ${item.file} right`} aria-keyshortcuts="r" onClick={pressed(() => void turn([item.id], 1))}>
                      <RotateIcon />
                    </button>
                  )}
                </figcaption>
              </figure>
            ))}
          </div>
          <div className={styles.bottom}>
            {undoButton}
            {!alone && (
              <button className="button" onClick={() => decide("both")}>
                Keep both
              </button>
            )}
            <button className="button" onClick={() => decide("neither")}>
              {alone ? "No" : "Neither"}
            </button>
            <button className="icon" onClick={zoom} aria-pressed={zoomed} aria-label={zoomed ? "Zoom out" : "Zoom in on the subject"}>
              <ZoomIcon />
            </button>
          </div>
        </div>
      )}
    </Page>
  );
}
