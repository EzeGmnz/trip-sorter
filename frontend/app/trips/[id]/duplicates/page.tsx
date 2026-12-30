"use client";

import { useRouter } from "next/navigation";
import { useEffect, useEffectEvent, useLayoutEffect, useRef, useState } from "react";
import { SaveStatus, useSession } from "@/components/App";
import { pressed, release } from "@/components/ChoiceBar";
import { BackIcon, CheckIcon, CloseIcon, LoupeIcon, NextIcon, UndoIcon, ZoomIcon } from "@/components/Icons";
import { Loupe } from "@/components/Loupe";
import { PairView } from "@/components/PairView";
import { Shot, toggleZoom } from "@/components/Photo";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { TurnButtons } from "@/components/TurnButtons";
import { Button, IconButton, IconLink, NextLink, Segmented } from "@/components/ui";
import { api, fileUrl, type Item, type SetUndo } from "@/lib/api";
import { toneStyle } from "@/lib/color";
import type { Outcome } from "@/lib/compare";
import { describeResult, isOver, keptIn, mark, play, startDuel, type Duel } from "@/lib/duel";
import { useLoupe } from "@/lib/fit";
import { land, landSoon } from "@/lib/focus";
import { count, number } from "@/lib/format";
import { hasModifier, isUndo, nameOf, useAction, useKeys, useMedia, useQuery, useReloadAfterJobs, useSize, useTitle, useTrip, useTripId, useTurn } from "@/lib/hooks";
import { CHOICES, decision, groupsOf, isKept, photoName, sharpest } from "@/lib/media";
import { nextSteps, stateOf } from "@/lib/next";
import { spotName, startOf } from "@/lib/loupe";
import { pictureOf } from "@/lib/picture";
import { Preloader, type Want } from "@/lib/preload";
import { say } from "@/lib/say";
import { leaveSettled, reseat, type Settled } from "@/lib/sets";
import { useLiveView, useZoomed } from "@/lib/view";
import { WHOLE } from "@/lib/zoom";
import styles from "./duplicates.module.css";

const TILE_FOOTER = 60;
const NONE: number[] = [];
/** The Mac answers these at once, so waiting longer only hides that it's asleep. */
const SOON = { timeout: 15000 };

/** The number of columns that shows the photos largest. */
function bestColumns(items: Item[], room: { w: number; h: number }) {
  const shape = Math.max(...items.map((i) => i.w / i.h || 1));
  let best = { columns: 1, width: 0 };
  for (let columns = 1; columns <= items.length; columns++) {
    const width = Math.min(room.w / columns, (room.h / Math.ceil(items.length / columns) - TILE_FOOTER) * shape);
    if (width > best.width) best = { columns, width };
  }
  return best.columns;
}

/** The keys that go through a pair. The arrows to the sides already change sets. */
const PICKS: Record<string, Outcome> = { "1": "first", "2": "second", ArrowUp: "both", ArrowDown: "neither" };
/** Where someone is in a set. The earlier steps are only for going back. */
type Place = { now: Duel; past: Duel[] };

export default function DuplicatesPage() {
  const id = useTripId();
  const { me, owner, queue, notify } = useSession();
  const [hold, setHold] = useState<number[]>([]);
  const { items, groups: settled, split, others, error, reload } = useMedia(id, hold);
  const { trip } = useTrip(id);
  useReloadAfterJobs(trip, reload);
  useTitle("Similar");
  const { turn } = useTurn(id, null);
  const router = useRouter();
  const [address, write] = useQuery(`/trips/${id}/duplicates`);
  const query = new URLSearchParams(address);
  const wanted = Number(query.get("group")) || null;
  // Opened from a photo while sorting: just this set, then back to where they were.
  const visiting = wanted !== null && query.get("from") === "sort";

  const [all, setAll] = useState(false);
  const [list, setList] = useState<number[]>();
  const [at, setAt] = useState(0);
  const [handled, setHandled] = useState<number | null>(null);
  const [history, setHistory] = useState<Settled[]>([]);
  const [places, setPlaces] = useState<Record<number, Place>>({});
  /** A shot opened from the strip, on its own. */
  const [opened, setOpened] = useState<number>();
  const [choice, setChoice] = useState<"album" | "share">("album");
  const [loupe, toggleLoupe] = useLoupe();
  /** Undo was pressed while something was being saved. */
  const [undoing, setUndoing] = useState(false);
  const view = useLiveView();
  const { busy, run } = useAction();
  const stage = useRef<HTMLDivElement>(null);
  const room = useSize(stage);

  useLayoutEffect(
    () => () => {
      setList(undefined);
      setHistory([]);
    },
    [],
  );

  const groups = items && settled ? groupsOf(items, settled, me.id, owner) : [];
  const idsFor = (everything: boolean) => groups.filter((g) => everything || (!g.resolved && !(split && g.items.some((m) => others?.has(m.id))))).map((g) => g.id);
  if (items && !list) {
    setList(idsFor(all));
    setAt(0);
    setHandled(null);
  } else if (list && wanted !== handled) {
    setHandled(wanted);
    if (wanted && visiting) {
      setList([wanted]);
      setAt(0);
    } else if (wanted && groups.some((g) => g.id === wanted)) {
      const everything = !list.includes(wanted);
      const next = everything ? idsFor(true) : list;
      setAll(all || everything);
      setList(next);
      setAt(next.indexOf(wanted));
    }
  } else if (list && settled && !visiting) {
    const moved = reseat(
      list,
      at,
      groups.map((g) => g.id),
      idsFor(false),
    );
    if (moved) {
      setList(moved.list);
      setAt(moved.at);
    }
  }

  const group = groups.find((g) => g.id === list?.[at]);
  const held = split && group ? group.items.map((m) => m.id) : NONE;
  if (held.join() !== hold.join()) setHold(held);
  // What someone else already decided in a split deck stays as it is.
  const isLocked = (m: Item) => !!m.decided && m.decided.by !== me.id;
  const free = group ? group.items.filter((m) => !isLocked(m)) : [];
  const marked = free.filter((m) => ![null, "maybe"].includes(decision(m, me.id)));
  const place: Place = (group && places[group.id]) ?? {
    now: startDuel(
      free.map((m) => m.id),
      Object.fromEntries(marked.map((m) => [m.id, isKept(decision(m, me.id))])),
    ),
    past: [],
  };
  const duel = place.now;
  const keep = keptIn(duel).filter((k) => free.some((m) => m.id === k));
  const best = group && sharpest(group.items);
  const single = !loupe && (room.w < 700 || room.h < 400);
  const over = isOver(duel);
  const pair = group ? duel.pair.flatMap((k) => group.items.find((m) => m.id === k) ?? []) : [];
  // With the loupe there's always one that shows large.
  const large = loupe && group ? (group.items.find((m) => m.id === opened) ?? group.items[0]) : undefined;
  const solo = loupe ? undefined : group?.items.find((m) => m.id === opened);

  // The next set takes the place of the one with the button that was pressed.
  useEffect(() => {
    const find = () => stage.current?.querySelector<HTMLElement>("button[aria-pressed]:enabled, figcaption button");
    if (!busy) land(find() ?? null);
    return landSoon(find);
  }, [group?.id, over, history.length, place.past.length, busy]);
  const told = useRef<number>(undefined);
  const tell = useEffectEvent((set: number | undefined) => {
    if (told.current !== undefined && told.current !== set && group && list) say(`Set ${number(at + 1)} of ${number(list.length)}. ${count(group.items.length, "shot")}, ${photoName(group.items[0], trip, false)}.`);
    told.current = set;
  });
  useEffect(() => tell(group?.id), [group?.id]);

  const move = (now: Duel) => group && setPlaces((all) => ({ ...all, [group.id]: { now, past: [...place.past, duel] } }));

  function pick(outcome: Outcome) {
    move(play(duel, outcome));
    view.set(WHOLE);
  }

  const [preloader] = useState(() => new Preloader());
  // The shots of this set in the order they come up, then the next one: its first two, or all of them with the loupe, which shows them together.
  const coming = groups.find((g) => g.id === list?.[at + 1])?.items ?? [];
  const soon = group ? [...group.items.filter((m) => pair.includes(m)), ...group.items.slice(duel.next), ...coming.slice(0, loupe ? coming.length : 2)] : [];
  // The Mac takes a moment to make a photo at full size, so the next set's spots are asked for while this one is looked at.
  const spots = loupe && group && coming.length ? coming.map((m) => fileUrl(m, spotName(m, startOf(coming)))) : [];
  const soonKey = [...soon.map((m) => `${m.id}.${m.v}`), ...spots].join();
  const load = useEffectEvent(() =>
    preloader.want([...soon.flatMap((m): Want[] => [{ source: { src: fileUrl(m, "thumb") } }, { source: pictureOf(m), large: true }]), ...spots.map((src): Want => ({ source: { src }, large: true }))]),
  );
  useEffect(() => load(), [soonKey]);

  function leave() {
    if (window.history.length > 1) router.back();
    else router.replace(`/trips/${id}/sort`);
  }

  function go(to: number) {
    if (!list) return;
    if (visiting) return leave();
    if (wanted) write("");
    setAt(Math.min(Math.max(0, to), list.length));
    view.set(WHOLE);
    setOpened(undefined);
  }

  function filter(everything: boolean) {
    if (wanted) write("");
    setAll(everything);
    setList(idsFor(everything));
    setAt(0);
    view.set(WHOLE);
  }

  function toggle(itemId: number) {
    if (free.some((m) => m.id === itemId)) move(mark(duel, itemId, !duel.marks[itemId]));
  }

  function confirm(ids: number[]) {
    if (!group || busy) return;
    void run(async () => {
      // A vote still waiting to be saved would otherwise land after this and change it back.
      if (!(await queue.flush())) return notify("Some earlier choices aren't saved yet. Try again in a moment.");
      const { undo, kept } = await api<{ undo: SetUndo; kept: number[] }>(`trips/${id}/groups/${group.id}`, { keep: ids, choice }, SOON);
      const set = { group: group.id, undo, at: Number(query.get("at")) || group.items[0].id };
      // Someone else can decide one in the same moment. Theirs came first.
      if (kept.some((k) => free.some((m) => m.id === k)))
        notify(`${count(kept.length, "photo was", "photos were")} already decided by someone else, so ${kept.length === 1 ? "it stays" : "they stay"} as ${kept.length === 1 ? "it was" : "they were"}.`);
      const marks = Object.fromEntries(free.map((m) => [m.id, ids.includes(m.id)]));
      setPlaces((all) => ({ ...all, [group.id]: { now: startDuel(duel.ids, { ...duel.marks, ...marks }), past: [] } }));
      if (visiting) leaveSettled(id, set);
      else setHistory((all) => [...all, set]);
      // Sorting should already show the result when it comes back.
      if (visiting) await reload();
      go(at + 1);
      if (!visiting) await reload();
    });
  }

  const undoWaiting = useEffectEvent(undo);
  useEffect(() => {
    if (!undoing || busy) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- it's done as soon as it starts
    setUndoing(false);
    undoWaiting();
  }, [undoing, busy]);

  function undo() {
    // First the steps in this set, which aren't saved yet.
    if (group && single && place.past.length) {
      setPlaces((all) => ({ ...all, [group.id]: { now: place.past.at(-1)!, past: place.past.slice(0, -1) } }));
      return view.set(WHOLE);
    }
    // The next set shows while the last one is still being saved. Undo then waits its turn instead of getting lost.
    if (busy) return setUndoing(true);
    const last = history.at(-1);
    if (!last || !list) return;
    void run(async () => {
      if (!(await queue.flush())) return notify("Some earlier choices aren't saved yet. Try again in a moment.");
      await api(`trips/${id}/groups/${last.group}`, { undo: last.undo }, SOON);
      setHistory((all) => all.filter((s) => s !== last));
      await reload();
      view.set(WHOLE);
      setOpened(undefined);
      // What was ticked stays ticked, so a slip takes one press to put right.
      if (!list.includes(last.group)) setList([last.group, ...list]);
      setAt(Math.max(0, list.indexOf(last.group)));
    });
  }

  /** The one being looked at: under the pointer, reached with Tab, or the only one showing. */
  function turnThis(turns: 1 | 3) {
    const tile = document.querySelector<HTMLElement>("li[data-shot]:hover, li[data-shot]:focus-within");
    const shot = document.querySelector<HTMLElement>("figure[data-shot]:hover, figure[data-shot]:focus-within");
    const itemId = large ? large.id : single ? (solo?.id ?? (Number(shot?.dataset.shot) || pair[0]?.id)) : Number(tile?.dataset.shot);
    const item = group?.items.find((m) => m.id === itemId);
    if (item) turnOne(item, turns);
  }

  function turnOne(item: Item, turns: 1 | 3) {
    view.set(WHOLE);
    void turn([item.id], turns);
  }

  const zoomed = useZoomed(view);
  const zoom = () => toggleZoom(view);

  useKeys((e) => {
    if (isUndo(e)) {
      e.preventDefault();
      return undo();
    }
    if (hasModifier(e) || !group || e.repeat) return;
    const position = Number(e.key);
    if (single && !over && !solo && PICKS[e.key]) pick(PICKS[e.key]);
    else if (position >= 1 && position <= group.items.length) toggle(group.items[position - 1].id);
    else if (e.key === "Enter" && (single ? over && free.length : keep.length)) confirm(keep);
    else if (e.key === "ArrowRight") go(at + 1);
    else if (e.key === "ArrowLeft") go(at - 1);
    else if (large && (e.key === "ArrowUp" || e.key === "ArrowDown")) setOpened(group.items[group.items.indexOf(large) + (e.key === "ArrowUp" ? -1 : 1)]?.id ?? large.id);
    else if (e.key === " " && !loupe) zoom();
    else if (e.key.toLowerCase() === "r") turnThis(e.shiftKey ? 3 : 1);
    else if (e.key === "Escape" && zoomed) view.set(WHOLE);
    else if (e.key === "Escape" && solo) setOpened(undefined);
    else if (e.key === "Escape" && visiting) leave();
    else return;
    e.preventDefault();
  });

  /** For after the last set. Ones that were skipped are for later. */
  const [next] = nextSteps({ ...stateOf({ items: items ?? [], groups: settled ?? {}, me: me.id, owner, split, trip }), sets: 0 });
  const rejected = free.length - keep.length;
  const lockedLabel = (item: Item) => `${nameOf(item.decided!.by)}: ${CHOICES[item.decided!.choice].label}`;
  const note = (item: Item) => (isLocked(item) ? lockedLabel(item) : item.id === best ? "Sharpest" : undefined);

  const keepButton = (item: Item) =>
    isLocked(item) ? (
      <span className={styles.locked}>{lockedLabel(item)}</span>
    ) : (
      <button
        className={styles.keep}
        aria-pressed={keep.includes(item.id)}
        aria-label={[`Keep ${item.file}`, `shot ${group!.items.indexOf(item) + 1}`, item.id === best && "sharpest"].filter(Boolean).join(", ")}
        onClick={(e) => {
          release(e);
          toggle(item.id);
        }}
      >
        <span className={styles.box}>{keep.includes(item.id) && <CheckIcon />}</span>
        Keep
      </button>
    );

  const turnButton = (item: Item) => (
    <div className={styles.turn}>
      <TurnButtons what={item.file} onTurn={(turns) => turnOne(item, turns)} />
    </div>
  );
  const steps = single && place.past.length > 0;
  const undoButton = (!visiting || steps) && (
    <IconButton className="over" aria-label={steps ? "Undo the last pick" : "Undo the last set"} aria-keyshortcuts="z" disabled={(!history.length && !steps) || busy} onClick={pressed(undo)}>
      <UndoIcon />
    </IconButton>
  );
  const backButton = !visiting && (
    <IconButton className="over" aria-label="Previous set" disabled={at === 0} onClick={() => go(at - 1)}>
      <BackIcon />
    </IconButton>
  );
  const nextButton = !visiting && group && (
    <IconButton className="over" aria-label={group.resolved ? "Next set" : "Skip this set"} onClick={() => go(at + 1)}>
      <NextIcon />
    </IconButton>
  );
  const albumOrShare = (
    <Segmented
      label="Put kept shots in"
      value={choice}
      onChange={setChoice}
      options={[
        { value: "album", label: "Album" },
        { value: "share", label: "Share" },
      ]}
    />
  );
  const strip = group && (
    <ul className={styles.strip} aria-label="Every shot in this set">
      {group.items.map((item, i) => {
        const kept = isLocked(item) ? isKept(item.decided!.choice) : duel.marks[item.id];
        return (
          <li key={item.id}>
            <button
              aria-current={(solo ? item === solo : pair.includes(item)) || undefined}
              data-kept={kept}
              aria-label={`Open shot ${i + 1}${kept ? ", kept" : kept === false ? ", rejected" : ""}${item.id === best ? ", sharpest" : ""}`}
              onClick={() => setOpened(item.id === opened ? undefined : item.id)}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={fileUrl(item, "thumb")} alt="" draggable={false} />
              {kept !== undefined && <span className={styles.mark}>{kept ? <CheckIcon /> : <CloseIcon />}</span>}
            </button>
          </li>
        );
      })}
    </ul>
  );

  return (
    <main className={styles.screen} data-tone style={toneStyle((group?.items[0] ?? trip)?.color)}>
      <header className={styles.top}>
        {visiting ? (
          <IconButton className="over" onClick={leave} aria-label="Back to sorting">
            <BackIcon />
          </IconButton>
        ) : (
          <IconLink className="over" href={`/trips/${id}`} aria-label="Back to trip">
            <BackIcon />
          </IconLink>
        )}
        <div className={styles.title}>
          <h1>Similar</h1>
          {!visiting && !!list?.length && at < list.length && (
            <span className={styles.progress}>
              {number(at + 1)} of {number(list.length)}
            </span>
          )}
          <SaveStatus />
        </div>
        {group && (
          <div className="panel">
            <IconButton
              className="over"
              aria-label={loupe ? "Compare next to each other" : "Compare with the loupe"}
              aria-pressed={loupe}
              onClick={pressed(() => {
                view.set(WHOLE);
                setOpened(undefined);
                toggleLoupe();
              })}
            >
              <LoupeIcon />
            </IconButton>
            {!loupe && !single && (
              <IconButton className="over" aria-label={zoomed ? "Zoom out" : "Zoom in on the subject"} aria-pressed={zoomed} onClick={pressed(zoom)}>
                <ZoomIcon />
              </IconButton>
            )}
          </div>
        )}
        {!visiting && (
          <Segmented
            label="Show"
            value={all ? "all" : "todo"}
            onChange={(v) => filter(v === "all")}
            options={[
              { value: "todo", label: "To do" },
              { value: "all", label: "All" },
            ]}
          />
        )}
      </header>

      <div ref={stage} className={styles.stage} data-single={(single && !!group) || undefined}>
        {!items && (error ? <ErrorNote error={error} retry={reload} /> : <Loading label="Loading photos" />)}
        {items && list && !group && (
          <Empty title={groups.length ? "Nothing left to choose" : "No similar shots found"}>
            <p className="muted">{groups.length ? "You've been through every set of similar shots here." : "When several shots of the same moment turn up, you can pick the best one here."}</p>
            {history.length > 0 && (
              <Button onClick={undo} disabled={busy}>
                Undo the last set
              </Button>
            )}
            <NextLink href={`/trips/${id}/${next.href}`} left={next.left}>
              {next.label}
            </NextLink>
          </Empty>
        )}
        {group && room.w > 0 && single && (
          <>
            {solo ? (
              <div className={styles.solo} data-testid="solo">
                <PairView items={[solo]} view={view} onPick={zoom} onTurn={turnOne} note={note} bare />
              </div>
            ) : over ? (
              <ul className={styles.result} data-testid="result">
                {group.items.map((item, i) => (
                  <li key={item.id} data-shot={item.id} data-kept={isLocked(item) ? isKept(item.decided!.choice) : keep.includes(item.id)}>
                    <button className={styles.tile} aria-label={`Open shot ${i + 1}`} onClick={() => setOpened(item.id)}>
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={fileUrl(item, group.items.length > 4 ? "thumb" : "view")} alt="" draggable={false} />
                    </button>
                    <div className={styles.caption}>
                      {keepButton(item)}
                      {item.id === best && <span>Sharpest</span>}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <PairView items={pair} view={view} onPick={pick} onTurn={turnOne} note={note} />
            )}
          </>
        )}
        {group && large && (
          <Loupe key={group.id} items={group.items} keep={keep} open={large} onOpen={(m) => setOpened(m.id)} onKeep={(m) => toggle(m.id)} onTurn={turnOne} isLocked={isLocked} note={note} />
        )}
        {group && room.w > 0 && !loupe && !single && (
          <ul className={styles.tiles} style={{ gridTemplateColumns: `repeat(${bestColumns(group.items, room)}, minmax(0, 1fr))` }}>
            {group.items.map((item, i) => (
              <li key={item.id} data-shot={item.id} className={keep.includes(item.id) ? styles.kept : undefined}>
                <div className={styles.photo}>
                  <Shot item={item} like={group.items[0]} view={view} onTap={() => toggle(item.id)} />
                </div>
                <div className={styles.caption}>
                  {keepButton(item)}
                  {item.id === best && <span className={styles.best}>Sharpest</span>}
                  {i < 9 && <kbd className="muted">{i + 1}</kbd>}
                  {turnButton(item)}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {group && single && (
        <footer className={styles.under} data-over={(over && !solo) || undefined}>
          {solo ? (
            <div className={styles.actions}>
              {keepButton(solo)}
              <Button onClick={() => setOpened(undefined)}>{over ? "Back to the result" : "Back to comparing"}</Button>
            </div>
          ) : over ? (
            <div className={styles.actions}>
              {albumOrShare}
              {free.length > 1 && <Button onClick={() => move(startDuel(free.map((m) => m.id)))}>Compare again</Button>}
            </div>
          ) : (
            <div className={`panel ${styles.pick}`}>
              {pair.length > 1 && (
                <Button data-choice="album" onClick={pressed(() => pick("both"))}>
                  <CheckIcon />
                  Keep both
                </Button>
              )}
              <Button data-choice="reject" onClick={pressed(() => pick("neither"))}>
                <CloseIcon />
                {pair.length > 1 ? "Reject both" : "Reject"}
              </Button>
            </div>
          )}
          {strip}
          <div className={styles.tools}>
            {(backButton || undoButton) && (
              <div className="panel">
                {backButton}
                {undoButton}
              </div>
            )}
            {over && !solo ? (
              <Button kind="primary" className={styles.confirm} disabled={!free.length || busy} onClick={() => confirm(keep)}>
                {free.length ? describeResult(keep.length, rejected) : "Already decided"}
              </Button>
            ) : (
              <p className={styles.compared} role="status">
                {number(duel.next)} of {count(duel.ids.length, "shot")}
              </p>
            )}
            {nextButton}
          </div>
        </footer>
      )}

      {group && !single && (
        <footer className={styles.bottom} data-loupe={loupe || undefined}>
          {(backButton || undoButton) && (
            <div className="panel">
              {backButton}
              {undoButton}
            </div>
          )}
          {albumOrShare}
          <Button className={styles.none} data-choice="reject" disabled={!free.length || busy} onClick={() => confirm([])}>
            <CloseIcon />
            Reject all
          </Button>
          <Button kind="primary" className={styles.confirm} disabled={!keep.length || busy} onClick={() => confirm(keep)}>
            {keep.length ? describeResult(keep.length, rejected) : "Press the ones to keep"}
          </Button>
          {nextButton}
        </footer>
      )}
    </main>
  );
}
