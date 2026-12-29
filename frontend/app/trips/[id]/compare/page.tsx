"use client";

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { SaveStatus, useSession } from "@/components/App";
import { pressed } from "@/components/ChoiceBar";
import { BackIcon, CheckIcon, CloseIcon, NextIcon, UndoIcon, ZoomIcon } from "@/components/Icons";
import { PairView } from "@/components/PairView";
import { toggleZoom } from "@/components/Photo";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { Button, IconButton, IconLink, NextLink } from "@/components/ui";
import { fileUrl, type Item } from "@/lib/api";
import { toneStyle } from "@/lib/color";
import { makePairs, settle, type Outcome } from "@/lib/compare";
import { land } from "@/lib/focus";
import { number } from "@/lib/format";
import { hasModifier, isUndo, useKeys, useMedia, useTitle, useTrip, useTripId, useTurn } from "@/lib/hooks";
import { ownVote, photoName, undoing, untouched, type Step } from "@/lib/media";
import { nextSteps, stateOf } from "@/lib/next";
import { pictureOf } from "@/lib/picture";
import { Preloader, type Want } from "@/lib/preload";
import { say } from "@/lib/say";
import { useLiveView, useZoomed } from "@/lib/view";
import { WHOLE } from "@/lib/zoom";
import styles from "./compare.module.css";

/** Pairs to have ready after the one on screen. */
const AHEAD = 2;
const KEYS: Record<string, Outcome> = { ArrowLeft: "first", ArrowRight: "second", ArrowUp: "both", ArrowDown: "neither" };

export default function ComparePage() {
  const id = useTripId();
  const { me, owner } = useSession();
  const { trip } = useTrip(id);
  useTitle("Compare");
  const { items, groups, byId, split, error, reload, changeAll, chooseAll } = useMedia(id);
  const { turn } = useTurn(id, null);
  const [pairs, setPairs] = useState<number[][]>();
  const [at, setAt] = useState(0);
  const [done, setDone] = useState<Record<number, Step[]>>({});
  const view = useLiveView();

  // In a split deck only the ones nobody was sure of are left to the owner. The rest are still going round.
  const waiting = (m: Item) => !m.error && (split ? owner && !!m.stuck : ownVote(m, me.id) === "maybe");
  const start = () => {
    setPairs(makePairs((items ?? []).filter(waiting)));
    setAt(0);
    setDone({});
  };
  useLayoutEffect(() => () => setPairs(undefined), []);
  if (items && !pairs) start();

  const pair = pairs?.[at]?.flatMap((mediaId) => byId.get(mediaId) ?? []);

  const alone = pair?.length === 1;

  const [preloader] = useState(() => new Preloader());
  const soon = useMemo(() => pairs?.slice(at, at + 1 + AHEAD).flatMap((ids) => ids.flatMap((mediaId) => byId.get(mediaId) ?? [])) ?? [], [pairs, at, byId]);
  useEffect(() => {
    preloader.want(soon.flatMap((m): Want[] => [{ source: { src: fileUrl(m, "thumb") } }, { source: pictureOf(m), large: true }]));
  }, [preloader, soon]);

  const stage = useRef<HTMLDivElement>(null);
  const first = pair?.[0]?.id;
  // Keep both isn't there for one on its own, and Undo can't be pressed on the first pair.
  useEffect(() => land(first ? stage.current?.querySelector<HTMLElement>(`[data-shot="${first}"] figcaption button`) : null), [first]);

  function go(to: number) {
    setAt(to);
    const next = pairs?.[to]?.flatMap((mediaId) => byId.get(mediaId) ?? []);
    if (next?.length) say(`Pair ${number(to + 1)} of ${number(pairs!.length)}. ${next.map((m) => photoName(m, trip, false)).join(". ")}.`);
    view.set(WHOLE);
  }

  function decide(outcome: Outcome) {
    if (!pair) return;
    const steps = chooseAll(
      settle(
        pair.map((m) => m.id),
        outcome,
      ).map(({ id: mediaId, choice }) => ({ item: byId.get(mediaId)!, choice })),
    );
    setDone((all) => ({ ...all, [at]: steps }));
    go(at + 1);
  }

  function undo() {
    if (!pairs || at === 0) return;
    // One that was skipped, or changed again elsewhere, has nothing to put back.
    const steps = (done[at - 1] ?? []).filter((s) => byId.has(s.id) && ownVote(byId.get(s.id)!, me.id) === s.choice && untouched(byId.get(s.id)!, s));
    changeAll(steps.map((s) => ({ id: s.id, change: undoing(s) })));
    setDone((all) => ({ ...all, [at - 1]: [] }));
    go(at - 1);
  }

  /** The one under the pointer or reached with Tab, or the only one. */
  function turnThis(turns: 1 | 3) {
    const figure = document.querySelector<HTMLElement>("figure[data-shot]:hover, figure[data-shot]:focus-within");
    const mediaId = alone ? pair[0].id : Number(figure?.dataset.shot);
    if (mediaId && byId.get(mediaId)?.kind === "photo") turnOne(mediaId, turns);
  }

  function turnOne(mediaId: number, turns: 1 | 3) {
    view.set(WHOLE);
    void turn([mediaId], turns);
  }

  const zoomed = useZoomed(view);
  const zoom = () => toggleZoom(view);

  useKeys((e) => {
    if (isUndo(e)) undo();
    else if (hasModifier(e) || e.repeat) return;
    else if (KEYS[e.key]) decide(alone ? (e.key === "ArrowRight" || e.key === "ArrowUp" ? "first" : "neither") : KEYS[e.key]);
    else if (e.key === " ") zoom();
    else if (e.key.toLowerCase() === "r") turnThis(e.shiftKey ? 3 : 1);
    else if (e.key === "Escape") view.set(WHOLE);
    else return;
    e.preventDefault();
  });

  const left = items?.filter(waiting).length ?? 0;
  /** For after the last pair. Ones that were skipped are for later. */
  const [next] = nextSteps({ ...stateOf({ items: items ?? [], groups: groups ?? {}, me: me.id, owner, split, trip }), unsure: 0 });
  return (
    <main className={styles.screen} data-tone style={toneStyle((pair?.[0] ?? items?.[0])?.color)}>
      <header className={styles.top}>
        <IconLink className="over" href={`/trips/${id}`} aria-label="Back to trip">
          <BackIcon />
        </IconLink>
        <div className={styles.title}>
          <h1>Compare</h1>
          {!!pair?.length && (
            <span className={styles.progress}>
              {number(at + 1)} of {number(pairs!.length)}
            </span>
          )}
          <SaveStatus />
        </div>
      </header>
      <div ref={stage} className={styles.stage}>
        {!items && (error ? <ErrorNote error={error} retry={reload} /> : <Loading label="Loading photos" />)}
        {pairs && !pair?.length && (
          <Empty title={pairs.length ? "That was the last pair" : "Nothing to compare"}>
            <p className="muted">
              {pairs.length ? "Your picks are in the album." : split ? "Photos that nobody was sure about end up here for the owner to settle, two at a time." : "Mark photos as Not sure while sorting, then settle them here two at a time."}
            </p>
            <div className="actions">
              {at > 0 && <Button onClick={undo}>Undo the last pair</Button>}
              {left > 0 && <Button onClick={start}>Go through the {number(left)} left</Button>}
            </div>
            <NextLink href={`/trips/${id}/${next.href}`} left={next.left}>
              {next.label}
            </NextLink>
          </Empty>
        )}
        {!!pair?.length && <PairView items={pair} view={view} onPick={decide} onTurn={(item, turns) => turnOne(item.id, turns)} keepLabel={alone ? "Album" : "Keep"} />}
      </div>
      {!!pair?.length && (
        <footer className={styles.bottom}>
          <div className="panel">
            {!alone && (
              <Button data-choice="album" onClick={pressed(() => decide("both"))}>
                <CheckIcon />
                Keep both
              </Button>
            )}
            <Button data-choice="reject" onClick={pressed(() => decide("neither"))}>
              <CloseIcon />
              {alone ? "No" : "Reject both"}
            </Button>
          </div>
          <div>
            <IconButton className="over" onClick={pressed(undo)} disabled={at === 0} aria-label="Undo" aria-keyshortcuts="z">
              <UndoIcon />
            </IconButton>
            <p className="muted small">{alone ? "One left on its own. Does it go in the album?" : "Pick one. The other is a No."}</p>
            <div className="panel">
              <IconButton className="over" onClick={pressed(zoom)} aria-pressed={zoomed} aria-label={zoomed ? "Zoom out" : "Zoom in on the subject"}>
                <ZoomIcon />
              </IconButton>
              <IconButton className="over" onClick={pressed(() => go(at + 1))} aria-label="Skip">
                <NextIcon />
              </IconButton>
            </div>
          </div>
        </footer>
      )}
    </main>
  );
}
