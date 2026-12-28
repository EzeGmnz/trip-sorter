"use client";

import Link from "next/link";
import { memo, useDeferredValue, useEffect, useMemo, useRef, useState, type MouseEvent, type PointerEvent } from "react";
import { useSession } from "@/components/App";
import { ChoiceBar } from "@/components/ChoiceBar";
import { Dialog } from "@/components/Dialog";
import { FilterPanel } from "@/components/FilterPanel";
import { BackIcon, CheckIcon, ChoiceIcon, CloseIcon, FilterIcon, NextIcon } from "@/components/Icons";
import { Page } from "@/components/Page";
import { nextZoom, Picture, poster, Shot } from "@/components/Photo";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { fileUrl, type Choice, type Item } from "@/lib/api";
import { applyFilter, describeFilter, EVERYTHING, filterQuery, similarGroups, TO_SORT } from "@/lib/filter";
import { clock, count, dayName, duration, number } from "@/lib/format";
import { ARROWS, neighbor } from "@/lib/grid";
import { hasModifier, isUndo, useFilter, useKeys, useMedia, useTrip, useTripId } from "@/lib/hooks";
import { byDay, CHOICES, otherVotes, ownVote } from "@/lib/media";
import { WHOLE, type View } from "@/lib/zoom";
import styles from "./grid.module.css";

const NOTHING: Item[] = [];

type TileProps = { item: Item; choice: Choice | null; selected?: boolean; focusable: boolean };

const Tile = memo(function Tile({ item, choice, selected, focusable }: TileProps) {
  const label = `${item.kind === "video" ? "Video" : "Photo"} ${item.file}, ${item.error ? "couldn't be opened" : choice ? CHOICES[choice].label : "not sorted"}`;
  return (
    <li className={styles.tile} data-id={item.id}>
      <button aria-label={label} aria-pressed={selected} tabIndex={focusable ? 0 : -1} data-choice={choice ?? undefined}>
        {item.error ? <span className={styles.broken}>{item.file}</span> : <Picture src={fileUrl(item, "thumb")} alt="" lazy />}
        {choice && (
          <span className={styles.badge} data-choice={choice}>
            <ChoiceIcon choice={choice} />
          </span>
        )}
        {item.kind === "video" && !item.error && <span className={styles.time}>{duration(item.seconds ?? 0)}</span>}
        {selected && (
          <span className={styles.selected}>
            <CheckIcon />
          </span>
        )}
      </button>
    </li>
  );
});

type DayProps = { day: string; items: Item[]; me: number; selecting: boolean; selected: string; focusId?: number };

const sameDay = (a: DayProps, b: DayProps) =>
  a.day === b.day && a.me === b.me && a.selecting === b.selecting && a.selected === b.selected && a.focusId === b.focusId && a.items.length === b.items.length && a.items.every((m, i) => m === b.items[i]);

/** Draws again only when something in this day changed, which keeps thousands of photos quick to sort. */
const Day = memo(function Day({ day, items, me, selecting, selected, focusId }: DayProps) {
  const chosen = new Set(selected.split(",").map(Number));
  const usable = items.filter((m) => !m.error);
  return (
    <section className={styles.day}>
      <header>
        <h2>{dayName(day)}</h2>
        {selecting && usable.length > 0 && (
          <button className="text-button" data-day={usable.map((m) => m.id).join()}>
            {usable.every((m) => chosen.has(m.id)) ? "Deselect day" : "Select day"}
          </button>
        )}
      </header>
      <ul className={styles.grid}>
        {items.map((item) => (
          <Tile key={item.id} item={item} choice={ownVote(item, me)} selected={selecting && !item.error ? chosen.has(item.id) : undefined} focusable={item.id === focusId} />
        ))}
      </ul>
    </section>
  );
}, sameDay);

type Bulk = { choice: Choice | null; items: { id: number; previous: Choice | null }[] };

export default function GridPage() {
  const id = useTripId();
  const { me, owner } = useSession();
  const { trip } = useTrip(id);
  const { items, byId, error, reload, vote, voteAll } = useMedia(id);
  const { filter, change, query, write } = useFilter(`/trips/${id}/grid`, EVERYTHING, owner);
  const key = filterQuery(filter, EVERYTHING);
  const viewer = useMemo(() => ({ me: me.id, similar: similarGroups(items ?? NOTHING) }), [me.id, items]);
  const visible = useMemo(() => applyFilter(items ?? NOTHING, filter, viewer), [items, filter, viewer]);
  // Thousands of tiles can take a moment to appear. The filters stay quick meanwhile.
  const drawn = useDeferredValue(visible);
  const days = useMemo(() => byDay(drawn), [drawn]);

  const [filtering, setFiltering] = useState(false);
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set());
  const [lastPicked, setLastPicked] = useState<number>();
  const [bulk, setBulk] = useState<Bulk>();
  const [focused, setFocused] = useState<number>();
  const list = useRef<HTMLDivElement>(null);
  const focusId = drawn.some((m) => m.id === focused) ? focused : drawn[0]?.id;
  const picked = useMemo(() => (selecting ? visible.filter((m) => selected.has(m.id)) : NOTHING), [selecting, visible, selected]);

  // The open photo is part of the address, so Back closes it instead of leaving the grid.
  const photo = Number(new URLSearchParams(query).get("photo")) || undefined;
  // The photos to step through stay put while choices change.
  const [steps, setSteps] = useState<number[]>([]);
  const pushed = useRef(false);
  const shown = photo === undefined ? undefined : byId.get(photo);
  const path = steps.includes(photo ?? 0) ? steps : visible.map((m) => m.id);
  const step = path.indexOf(photo ?? 0);
  const withPhoto = (photoId: number) => [key, `photo=${photoId}`].filter(Boolean).join("&");

  const focusTile = (tileId: number) => list.current?.querySelector<HTMLElement>(`[data-id="${tileId}"] button`)?.focus();

  function open(photoId: number) {
    setSteps(visible.map((m) => m.id));
    pushed.current = true;
    write(withPhoto(photoId), true);
  }

  function close() {
    if (pushed.current) window.history.back();
    else write(key);
  }

  const lastPhoto = useRef<number>(undefined);
  useEffect(() => {
    if (photo !== undefined) {
      lastPhoto.current = photo;
      return;
    }
    pushed.current = false;
    if (lastPhoto.current === undefined) return;
    // Lands on the photo that was open last, which may not be the one that was tapped.
    focusTile(lastPhoto.current);
    lastPhoto.current = undefined;
  }, [photo]);

  function pick(itemId: number, range: boolean) {
    const next = new Set(selected);
    const from = drawn.findIndex((m) => m.id === lastPicked);
    const to = drawn.findIndex((m) => m.id === itemId);
    if (range && from >= 0) drawn.slice(Math.min(from, to), Math.max(from, to) + 1).forEach((m) => !m.error && next.add(m.id));
    else if (!next.delete(itemId)) next.add(itemId);
    setSelected(next);
    setLastPicked(itemId);
  }

  function pickDay(ids: number[]) {
    const next = new Set(selected);
    const all = ids.every((itemId) => next.has(itemId));
    ids.forEach((itemId) => (all ? next.delete(itemId) : next.add(itemId)));
    setSelected(next);
  }

  // One handler for every tile, so none of them has to change when this page does.
  function press(e: MouseEvent<HTMLElement>) {
    const target = e.target as Element;
    const day = target.closest<HTMLElement>("[data-day]")?.dataset.day;
    if (day) return pickDay(day.split(",").map(Number));
    const itemId = Number(target.closest<HTMLElement>("li[data-id]")?.dataset.id);
    const item = byId.get(itemId);
    if (!item) return;
    setFocused(itemId);
    if (!selecting) open(itemId);
    else if (!item.error) pick(itemId, e.shiftKey);
  }

  function apply(choice: Choice | null) {
    const changed = picked.filter((m) => ownVote(m, me.id) !== choice);
    setBulk({ choice, items: changed.map((m) => ({ id: m.id, previous: ownVote(m, me.id) })) });
    setSelected(new Set());
    if (changed.length) voteAll(changed.map((m) => ({ id: m.id, choice })));
  }

  function undoBulk() {
    if (!bulk) return;
    // Leaves alone anything that was changed again since.
    const same = bulk.items.filter((b) => byId.has(b.id) && ownVote(byId.get(b.id)!, me.id) === bulk.choice);
    voteAll(same.map((b) => ({ id: b.id, choice: b.previous })));
    setBulk(undefined);
  }

  function stopSelecting() {
    setSelecting(false);
    setSelected(new Set());
    setBulk(undefined);
  }

  useKeys((e) => {
    if (isUndo(e)) undoBulk();
    else if (selecting && e.key === "a" && (e.metaKey || e.ctrlKey)) setSelected(new Set(visible.filter((m) => !m.error).map((m) => m.id)));
    else if (hasModifier(e)) return;
    else if (ARROWS.includes(e.key) && focusId !== undefined) {
      const tiles = list.current?.querySelector("ul");
      const columns = tiles ? getComputedStyle(tiles).gridTemplateColumns.split(" ").length : 1;
      // The first press shows where you are instead of moving on from an unseen place.
      const onTile = (e.target as HTMLElement).closest("li[data-id]");
      const at = drawn.findIndex((m) => m.id === focusId);
      const next = drawn[
        onTile
          ? neighbor(
              days.map((d) => d.items.length),
              at,
              e.key,
              columns,
            )
          : at
      ];
      setFocused(next.id);
      focusTile(next.id);
    } else if (e.key === "f") setFiltering(!filtering);
    else if (e.key === "Escape" && filtering) setFiltering(false);
    else if (e.key === "Escape" && selecting) stopSelecting();
    else return;
    e.preventDefault();
  });

  const summary = describeFilter(filter, trip?.sources);
  const clear = () => change((now) => ({ ...EVERYTHING, newest: now.newest }));

  return (
    <div className={styles.page} data-panel={filtering || undefined} data-bar={selecting || undefined}>
      <Page
        title="Grid"
        back={{ href: `/trips/${id}`, label: "trip" }}
        wide
        action={
          items && (
            <>
              <button className="button" onClick={() => (selecting ? stopSelecting() : setSelecting(true))}>
                {selecting ? "Done" : "Select"}
              </button>
              <button className="button" onClick={() => setFiltering(!filtering)} aria-expanded={filtering} aria-keyshortcuts="f">
                <FilterIcon />
                Filters
              </button>
            </>
          )
        }
      >
        {!items && (error ? <ErrorNote error={error} retry={reload} /> : <Loading label="Loading photos" />)}
        {items && (
          <div className={styles.summary} data-filtered={!!summary || undefined}>
            <p>
              {summary && <strong>{summary}</strong>} <span className="muted">{count(visible.length, "item")}</span>
            </p>
            {summary && (
              <button className="text-button" onClick={clear}>
                Clear filters
              </button>
            )}
            {visible.length > 0 && !selecting && (
              <Link className={styles.sort} href={`/trips/${id}/sort${key === "choice=todo" ? "" : `?${filterQuery(filter, TO_SORT)}`}`}>
                Sort these
              </Link>
            )}
          </div>
        )}
        {items && !visible.length && (
          <Empty title={items.length ? "Nothing matches these filters" : "No photos yet"}>
            {items.length > 0 && (
              <>
                <p className="muted">{summary}</p>
                <button className="button primary" onClick={clear}>
                  Clear filters
                </button>
              </>
            )}
          </Empty>
        )}
        {/* The tiles inside are buttons. This only gathers their clicks. */}
        <div ref={list} onClick={press}>
          {days.map(({ day, items: shots }, i) => (
            <Day
              key={`${day}-${i}`}
              day={day}
              items={shots}
              me={me.id}
              selecting={selecting}
              selected={
                picked.length
                  ? shots
                      .filter((m) => selected.has(m.id))
                      .map((m) => m.id)
                      .join()
                  : ""
              }
              focusId={shots.some((m) => m.id === focusId) ? focusId : undefined}
            />
          ))}
        </div>
      </Page>

      {selecting && (
        <section className={styles.bar} aria-label="Selected photos">
          <div>
            <p role="status">
              {picked.length || !bulk
                ? `${number(picked.length)} selected`
                : !bulk.items.length
                  ? "Nothing needed changing"
                  : bulk.choice
                    ? `${count(bulk.items.length, "item")} marked ${CHOICES[bulk.choice].label}`
                    : `${count(bulk.items.length, "item")} cleared`}
            </p>
            {!!bulk?.items.length && !picked.length && (
              <button className="text-button" onClick={undoBulk} aria-keyshortcuts="z">
                Undo
              </button>
            )}
            {picked.length > 0 && (
              <button className="text-button" onClick={() => apply(null)}>
                Clear choice
              </button>
            )}
          </div>
          <ChoiceBar onChoose={apply} disabled={!picked.length} />
        </section>
      )}

      {filtering && items && (
        <FilterPanel
          items={items}
          filter={filter}
          viewer={viewer}
          owner={owner}
          sources={trip?.sources ?? []}
          found={visible.length}
          change={change}
          atRest={!summary}
          onClear={clear}
          onClose={() => setFiltering(false)}
        />
      )}

      {shown && (
        <Detail
          item={shown}
          choice={ownVote(shown, me.id)}
          others={otherVotes(shown, me.id).map(([person, c]) => `${trip?.people.find((p) => p.id === Number(person))?.name ?? "Someone"}: ${CHOICES[c].label}`)}
          first={step <= 0}
          last={step === path.length - 1}
          onStep={(by) => path[step + by] !== undefined && write(withPhoto(path[step + by]))}
          onChoose={(choice) => vote(shown.id, ownVote(shown, me.id) === choice ? null : choice)}
          onClose={close}
        />
      )}
    </div>
  );
}

type DetailProps = { item: Item; choice: Choice | null; others: string[]; first: boolean; last: boolean; onStep: (by: number) => void; onChoose: (choice: Choice) => void; onClose: () => void };

const sideways = (x: number, y: number) => Math.abs(x) > 40 && Math.abs(x) > 2 * Math.abs(y);

function Detail({ item, choice, others, first, last, onStep, onChoose, onClose }: DetailProps) {
  const [zoom, setZoom] = useState<{ id?: number; view: View }>({ view: WHOLE });
  const start = useRef<{ x: number; y: number }>(undefined);
  const view = zoom.id === item.id ? zoom.view : WHOLE;
  const setView = (next: View) => setZoom({ id: item.id, view: next });
  const toggleZoom = () => setView(nextZoom(view));

  useKeys((e) => {
    if (hasModifier(e)) return;
    if (e.key === "ArrowLeft") onStep(-1);
    else if (e.key === "ArrowRight") onStep(1);
    else if (e.key === " " && item.kind === "photo") toggleZoom();
    else return;
    e.preventDefault();
  }, true);

  function lift(e: PointerEvent) {
    const from = start.current;
    start.current = undefined;
    if (from && sideways(e.clientX - from.x, e.clientY - from.y)) onStep(e.clientX < from.x ? 1 : -1);
  }

  return (
    <Dialog title={item.file} onClose={onClose} full>
      <div className={styles.detail}>
        <header>
          <button className="icon" onClick={onClose} aria-label="Close" data-autofocus>
            <CloseIcon />
          </button>
          <p>
            {item.file} <span className="muted">{clock(item.taken)}</span>
          </p>
          <button className="icon" onClick={() => onStep(-1)} disabled={first} aria-label="Previous">
            <BackIcon />
          </button>
          <button className="icon" onClick={() => onStep(1)} disabled={last} aria-label="Next">
            <NextIcon />
          </button>
        </header>
        <div className={styles.large}>
          {item.error ? (
            <p className={styles.problem}>This file couldn&apos;t be opened. {item.error}</p>
          ) : item.kind === "video" ? (
            <div onPointerDown={(e) => (start.current = { x: e.clientX, y: e.clientY })} onPointerUp={lift}>
              <video key={item.id} src={fileUrl(item, "play")} poster={poster(item)} controls playsInline autoPlay muted loop />
            </div>
          ) : (
            <Shot
              key={item.id}
              item={item}
              view={view}
              onView={setView}
              onTap={toggleZoom}
              swipe={{ move: () => {}, cancel: () => {}, end: (by) => sideways(by.x, by.y) && onStep(by.x < 0 ? 1 : -1) }}
            />
          )}
        </div>
        <ChoiceBar value={choice} onChoose={onChoose} disabled={!!item.error} />
        <p className={`muted small ${styles.help}`}>
          {others.length > 0 && <span>{others.join(", ")}. </span>}
          {item.state === "rejected" ? "This one is in the Rejects folder. Change your choice and finish again to bring it back." : choice ? "Tap your choice again to clear it." : ""}
        </p>
      </div>
    </Dialog>
  );
}
