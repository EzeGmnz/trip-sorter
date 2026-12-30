"use client";

import Link from "next/link";
import { AnimatePresence, motion } from "motion/react";
import { memo, useDeferredValue, useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState, type MouseEvent, type CSSProperties, type ReactNode } from "react";
import { useSession } from "@/components/App";
import { ChoiceBar, numberChoice, pressed, release } from "@/components/ChoiceBar";
import { Dialog } from "@/components/Dialog";
import { Download } from "@/components/Download";
import { CollectionEdit } from "@/components/CollectionEdit";
import { CollectionPicker } from "@/components/CollectionPicker";
import { ChoiceTabs, FilterParts } from "@/components/FilterBar";
import { Facet, FilterPanel } from "@/components/FilterPanel";
import { FramePicker } from "@/components/FramePicker";
import { LookPicker } from "@/components/LookPicker";
import { OpenIn } from "@/components/OpenIn";
import { PartPicker } from "@/components/PartPicker";
import { PhotoMap } from "@/components/PhotoMap";
import { BackIcon, CheckIcon, ChoiceIcon, CloseIcon, FilterIcon, LargerIcon, NextIcon, SearchIcon, SelectIcon, SmallerIcon, UndoIcon } from "@/components/Icons";
import { Page } from "@/components/Page";
import { Slides } from "@/components/Slides";
import { Search } from "@/components/Search";
import { ItemPicture, toggleZoom } from "@/components/Photo";
import { PhotoEdit } from "@/components/PhotoEdit";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { TurnButtons } from "@/components/TurnButtons";
import { ContactStrip } from "@/components/ContactStrip";
import { Button, ButtonLink, IconButton, Segmented } from "@/components/ui";
import { type Choice, type Item, type PickedLook } from "@/lib/api";
import { applyFilter, describeFilter, EVERYTHING, filterQuery, hasMore, reviewFlags, similarGroups, TO_SORT, type ReviewFlag } from "@/lib/filter";
import { toneStyle } from "@/lib/color";
import { land } from "@/lib/focus";
import { saidAt } from "@/lib/clock";
import { clock, count, dayName, duration, number, shortDay } from "@/lib/format";
import { ARROWS, neighbor, piecesOf, shapeOf, SIZES, useNear, useTiles, useWidth } from "@/lib/grid";
import { GLIDE } from "@/lib/motion";
import { hasModifier, isUndo, nameOf, useFilter, useFound, useKeys, useMedia, useReloadAfterJobs, useTrip, useTripId, useTurn } from "@/lib/hooks";
import { byDay, CHOICES, coverOf, decision, differs, isKept, opinions, ORDERS, ownVote, photoName, undoing, untouched, type Step } from "@/lib/media";
import { say } from "@/lib/say";
import { useLiveView } from "@/lib/view";
import { WHOLE } from "@/lib/zoom";
import styles from "./grid.module.css";

const NOTHING: Item[] = [];

/** Short enough for a tile: who picked it, or what someone else said. */
function whoChose(item: Item, me: number, review: ReviewFlag) {
  if (review !== "picks")
    return opinions(item, me)
      .map(([person, choice]) => `${nameOf(person)}: ${CHOICES[choice].label}`)
      .join(", ");
  const pickers = item.decided
    ? [item.decided.by]
    : Object.keys(item.votes)
        .map(Number)
        .filter((person) => isKept(item.votes[person]));
  return pickers.map((person) => (person === me ? "You" : nameOf(person))).join(", ");
}

type TileProps = { item: Item; choice: Choice | null; note?: string; selected?: boolean; focusable: boolean };

/** With more tiles than this, moving them all would be slower than it looks. */
const FEW = 150;

const Tile = memo(function Tile({ item, choice, note, selected, focusable }: TileProps) {
  const label = [`${item.kind === "video" ? "Video" : "Photo"} ${item.file}`, item.error ? "couldn't be opened" : choice ? CHOICES[choice].label : "not sorted", note, !item.error && clock(item.taken)].filter(Boolean).join(", ");
  return (
    <button aria-label={label} aria-pressed={selected} tabIndex={focusable ? 0 : -1} data-choice={choice ?? undefined}>
      {item.error ? <span className={styles.broken}>{item.file}</span> : <ItemPicture item={item} name="thumb" alt="" lazy />}
      {choice && (
        <span className={styles.tag} data-choice={choice}>
          <ChoiceIcon choice={choice} />
        </span>
      )}
      {item.kind === "video" && !item.error && <span className={styles.time}>{duration(item.seconds ?? 0)}</span>}
      {note && <span className={styles.note}>{note}</span>}
      {selected && (
        <span className={styles.selected}>
          <CheckIcon />
        </span>
      )}
    </button>
  );
});

type DayProps = {
  /** Nothing when they aren't from one day. */ day: string;
  /** The parts of the trip these are from, or the day itself. */ title: string;
  about: string;
  items: Item[];
  me: number;
  /** Which review list this is, to say what others chose. */ review?: ReviewFlag;
  selecting: boolean;
  selected: string;
  focusId?: number;
  /** Photos that leave fade out, and the rest close the gap. */ moving: boolean;
  /** How wide the rows are, and how high at least. */ width: number;
  row: number;
  square: boolean;
};

const sameDay = (a: DayProps, b: DayProps) =>
  a.day === b.day &&
  a.title === b.title &&
  a.about === b.about &&
  a.me === b.me &&
  a.review === b.review &&
  a.selecting === b.selecting &&
  a.selected === b.selected &&
  a.focusId === b.focusId &&
  a.moving === b.moving &&
  a.width === b.width &&
  a.row === b.row &&
  a.square === b.square &&
  a.items.length === b.items.length &&
  a.items.every((m, i) => m === b.items[i]);

/** Draws again only when something in it changed, which keeps thousands of photos quick to sort. */
const Day = memo(function Day({ day, title, about, items, me, review, selecting, selected, focusId, moving, width, row, square }: DayProps) {
  const chosen = new Set(selected.split(",").map(Number));
  const usable = items.filter((m) => !m.error);
  const pieces = useMemo(() => (moving ? [] : piecesOf(items.map((m) => (square ? 1 : shapeOf(m))), width, row)), [items, moving, width, row, square]);
  const focused = pieces.findIndex(({ from, to }) => items.slice(from, to).some((m) => m.id === focusId));
  const tileOf = (item: Item) => (
    <Tile item={item} choice={decision(item, me)} note={review && whoChose(item, me, review)} selected={selecting && !item.error ? chosen.has(item.id) : undefined} focusable={item.id === focusId} />
  );
  return (
    <section className={styles.day} data-tone style={toneStyle(coverOf(usable, me)?.color)}>
      <header>
        <div>
          <h2 className="display">{title}</h2>
          <p>
            {about}
            {selecting && usable.length > 0 && (
              <Button kind="text" data-day={usable.map((m) => m.id).join()}>
                {usable.every((m) => chosen.has(m.id)) ? "Deselect" : "Select"} {day ? "day" : "all"}
              </Button>
            )}
          </p>
          <ContactStrip className={styles.strip} items={usable} me={me} />
        </div>
      </header>
      <div className={styles.grid}>
        {moving ? (
          <ul>
            <AnimatePresence mode="popLayout" initial={false}>
              {items.map((item) => (
                <motion.li key={item.id} className={styles.tile} style={shaped(item)} data-id={item.id} layout="position" exit={{ opacity: 0, scale: 0.9, transition: { duration: 0.14 } }} transition={GLIDE}>
                  {tileOf(item)}
                </motion.li>
              ))}
            </AnimatePresence>
          </ul>
        ) : (
          pieces.map(({ from, to, height }, i) => (
            <Near key={i} height={height} always={focused >= 0 && Math.abs(i - focused) < 2}>
              {() =>
                items.slice(from, to).map((item) => (
                  <li key={item.id} className={styles.tile} style={shaped(item)} data-id={item.id}>
                    {tileOf(item)}
                  </li>
                ))
              }
            </Near>
          ))
        )}
      </div>
    </section>
  );
}, sameDay);

/** Every row is one height, so a tile's width follows from its shape. */
const shaped = (item: Item) => ({ "--shape": shapeOf(item) }) as CSSProperties;

/** Some rows of photos, which are only drawn while they're near the screen. Thousands of tiles at once make a phone stand still. */
function Near({ height, always, children }: { height: number; always: boolean; children: () => ReactNode }) {
  const [box, near] = useNear<HTMLUListElement>();
  return (
    <ul ref={box} style={{ height }}>
      {(near || always) && children()}
    </ul>
  );
}

type Change = {
  choice: Choice | null;
  steps: Step[];
  /** Made in an open photo, so undoing it goes back there. */
  open?: boolean;
};

export default function GridPage() {
  const id = useTripId();
  const { me, owner, notify } = useSession();
  const { trip, reload: reloadTrip } = useTrip(id);
  const { items, byId, split, error, reload, changeAll, chooseAll } = useMedia(id);
  useReloadAfterJobs(trip, reload);
  const { filter, change, query, write } = useFilter(`/trips/${id}/grid`, EVERYTHING);
  const key = filterQuery(filter, EVERYTHING);
  const { turn, held } = useTurn(id, filter.unsure ? key : null);
  const { found, on: searchable, left: unseen, looking, again } = useFound(id, filter.find, trip?.ready);
  const viewer = useMemo(() => ({ me: me.id, similar: similarGroups(items ?? NOTHING), held, found }), [me.id, items, held, found]);
  const visible = useMemo(() => applyFilter(items ?? NOTHING, filter, viewer), [items, filter, viewer]);
  // Thousands of tiles can take a moment to appear. The filters stay quick meanwhile.
  const drawn = useDeferredValue(visible);
  // By sharpness or by how well they match, neighbors come from different days.
  const mixed = filter.order === "best" ? filter.find : filter.order === "soft" ? ORDERS.soft : "";
  const days = useMemo(() => (mixed ? (drawn.length ? [{ day: "", title: mixed, items: drawn }] : []) : byDay(drawn).map(({ day, items: shots }) => ({ day, title: "", items: shots }))), [drawn, mixed]);
  const tiles = useTiles();

  const [filtering, setFiltering] = useState(false);
  const [selecting, setSelecting] = useState(false);
  /** Choosing a part of the trip for the selected ones. */
  const [placing, setPlacing] = useState(false);
  const [dressing, setDressing] = useState(false);
  const [adjusting, setAdjusting] = useState(false);
  const [searching, setSearching] = useState(false);
  /** Putting the selected ones together under a name. */
  const [collecting, setCollecting] = useState(false);
  const [editing, setEditing] = useState(false);
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set());
  const [lastPicked, setLastPicked] = useState<number>();
  const [history, setHistory] = useState<Change[]>([]);
  /** The change the bar at the bottom tells about. */
  const [bulk, setBulk] = useState<Change>();
  const [focused, setFocused] = useState<number>();
  const list = useRef<HTMLDivElement>(null);
  const width = useWidth(list, `.${styles.grid}`, days.length > 0);
  const focusId = drawn.some((m) => m.id === focused) ? focused : drawn[0]?.id;
  const picked = useMemo(() => (selecting ? visible.filter((m) => selected.has(m.id)) : NOTHING), [selecting, visible, selected]);
  const photosPicked = useMemo(() => picked.filter((m) => m.kind === "photo" && !m.error), [picked]);

  // The open photo is part of the address, so Back closes it instead of leaving the grid.
  const photo = Number(new URLSearchParams(query).get("photo")) || undefined;
  // The photos to step through stay put while choices change.
  const [steps, setSteps] = useState<number[]>([]);
  const pushed = useRef(false);
  const shown = photo === undefined ? undefined : byId.get(photo);
  const path = steps.includes(photo ?? 0) ? steps : visible.map((m) => m.id);
  const step = path.indexOf(photo ?? 0);
  const withPhoto = (photoId: number) => [key, `photo=${photoId}`].filter(Boolean).join("&");

  // One that's far from the screen has to be drawn first.
  const toFocus = useRef<number>(undefined);
  function focusTile(tileId: number) {
    setFocused(tileId);
    toFocus.current = tileId;
    list.current?.querySelector<HTMLElement>(`[data-id="${tileId}"] button`)?.focus();
  }
  useEffect(() => {
    if (toFocus.current !== focused) return;
    toFocus.current = undefined;
    const tile = list.current?.querySelector<HTMLElement>(`[data-id="${focused}"] button`);
    if (tile !== document.activeElement) tile?.focus();
  }, [focused]);

  function open(photoId: number) {
    setSteps(visible.map((m) => m.id));
    pushed.current = true;
    write(withPhoto(photoId), true);
  }

  function stepBy(by: number) {
    // From the address, which is ahead of this page when someone presses quickly.
    const next = path[path.indexOf(Number(new URLSearchParams(window.location.search).get("photo"))) + by];
    if (next !== undefined) write(withPhoto(next));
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
    const steps = chooseAll(picked.filter((m) => differs(m, me.id, choice)).map((item) => ({ item, choice })));
    const change = { choice, steps };
    setBulk(change);
    setSelected(new Set());
    if (steps.length) setHistory((all) => [...all, change]);
  }

  function chooseOpen(item: Item, pressedChoice: Choice) {
    const choice = differs(item, me.id, pressedChoice) ? pressedChoice : null;
    const steps = chooseAll([{ item, choice }]);
    setHistory((all) => [...all, { choice, steps, open: true }]);
  }

  // They stay selected, so one more turn is one more press.
  const turnPicked = (turns: 0 | 1 | 3) =>
    void turn(
      picked.filter((m) => m.kind === "photo").map((m) => m.id),
      turns,
    );

  function undo() {
    const last = history.at(-1);
    if (!last) return;
    // Leaves alone anything that was changed again since.
    const same = last.steps.filter((s) => byId.has(s.id) && ownVote(byId.get(s.id)!, me.id) === s.choice && untouched(byId.get(s.id)!, s));
    changeAll(same.map((s) => ({ id: s.id, change: undoing(s) })));
    if (same.length < last.steps.length) notify(`${count(last.steps.length - same.length, "photo")} changed again since, so ${last.steps.length - same.length === 1 ? "it stays" : "they stay"}.`);
    setHistory(history.slice(0, -1));
    setBulk(undefined);
    if (photo !== undefined) write(withPhoto(last.steps[0].id));
    else if (!selecting) {
      // Shows where it happened, and leaves Undo within reach for another press.
      focusTile(last.steps[0].id);
    }
  }

  /** Confirms a guessed rotation. Going through the ones to check, that moves on to the next. */
  async function confirmTurn(itemId: number) {
    await turn([itemId], 0);
    if (filter.unsure && path[step + 1] !== undefined) write(withPhoto(path[step + 1]));
  }

  const usable = useMemo(() => visible.filter((m) => !m.error), [visible]);
  const selectAll = () => setSelected(new Set(usable.map((m) => m.id)));

  function stopSelecting() {
    setSelecting(false);
    setSelected(new Set());
    setBulk(undefined);
  }

  // The filters say it themselves while they're open.
  const told = useRef<string>(undefined);
  const tellFound = useEffectEvent(() => {
    if (told.current !== undefined && told.current !== key && !filtering) say(count(visible.length, "item"));
    told.current = key;
  });
  const settled = !!items && !looking;
  useEffect(() => {
    if (settled) tellFound();
  }, [key, settled]);

  // Select and Done stand in for each other, and so do the buttons for what's selected.
  const start = useRef<HTMLButtonElement>(null);
  const bar = useRef<HTMLElement>(null);
  useEffect(() => land(selecting ? bar.current?.querySelector<HTMLElement>("button:enabled") : start.current), [selecting, bulk, picked.length]);

  useKeys((e) => {
    if (isUndo(e)) undo();
    else if (selecting && e.key === "a" && (e.metaKey || e.ctrlKey)) selectAll();
    else if (hasModifier(e)) return;
    else if (picked.length && numberChoice(e.key)) apply(numberChoice(e.key)!);
    else if (picked.length && e.key.toLowerCase() === "r") turnPicked(e.shiftKey ? 3 : 1);
    else if (e.key === "-") tiles.resize(-1);
    else if (e.key === "+" || e.key === "=") tiles.resize(1);
    else if (ARROWS.includes(e.key) && focusId !== undefined) {
      // The first press shows where you are instead of moving on from an unseen place.
      const onTile = (e.target as HTMLElement).closest("li[data-id]");
      const at = drawn.findIndex((m) => m.id === focusId);
      const there = new Map([...list.current!.querySelectorAll<HTMLElement>("li[data-id]")].map((li) => [Number(li.dataset.id), li.getBoundingClientRect()]));
      const boxes = () => drawn.map((m) => there.get(m.id)).map((box) => box && { x: box.x, y: box.y, w: box.width });
      const next = drawn[onTile ? neighbor(boxes(), at, e.key) : at];
      focusTile(next.id);
    } else if (e.key === "/") setSearching(true);
    else if (e.key === "f") setFiltering(!filtering);
    else if (e.key === "Escape" && filtering) setFiltering(false);
    else if (e.key === "Escape" && selecting) stopSelecting();
    else return;
    e.preventDefault();
  });

  const partsOf = (shots: Item[]) => {
    const there = new Set(shots.map((m) => m.part));
    return (trip?.parts ?? [])
      .filter((p) => there.has(p.id))
      .map((p) => p.name)
      .join(", ");
  };
  const review = reviewFlags(split).find((flag) => filter[flag]);
  const summary = describeFilter(filter, trip?.sources, trip?.who, trip?.parts, trip?.collections);
  const collection = filter.set.length === 1 ? trip?.collections.find((c) => c.id === filter.set[0]) : undefined;
  const more = hasMore(filter, found);
  const showMore = () => change((now) => ({ more: now.more + 1 }));
  const clear = () => change((now) => ({ ...EVERYTHING, order: now.order }));

  return (
    <div className={styles.page} data-tone style={toneStyle(trip?.color)} data-panel={filtering || undefined}>
      <Page
        title="Grid"
        back={{ href: `/trips/${id}`, label: "trip" }}
        wide
        nav={{ trip: id, on: "Grid" }}
        color={trip?.color}
        action={
          items && (
            <>
              {selecting ? (
                <button className="chip" onClick={stopSelecting}>
                  Done
                </button>
              ) : (
                <IconButton ref={start} className="over" aria-label="Select" onClick={() => setSelecting(true)}>
                  <SelectIcon />
                </IconButton>
              )}
              <IconButton className="over" aria-label="Filters" onClick={() => setFiltering(!filtering)} aria-expanded={filtering} aria-keyshortcuts="f">
                <FilterIcon />
              </IconButton>
            </>
          )
        }
      >
        {!items && (error ? <ErrorNote error={error} retry={reload} /> : <Loading label="Loading photos" />)}
        {items && (
          <div className={styles.toolbar} data-filtered={!!summary || undefined}>
            <p>{count(visible.length, "item")}</p>
            <FilterParts filter={filter} sources={trip?.sources ?? []} people={trip?.who ?? []} parts={trip?.parts ?? []} collections={trip?.collections ?? []} change={change} onClear={clear} />
            {!selecting && (usable.length > 0 || collection) && (
              <div>
                {usable.length > 0 && (
                  <Link className="chip" href={`/trips/${id}/sort${key === "choice=todo" ? "" : `?${filterQuery(filter, TO_SORT)}`}`}>
                    Sort these
                  </Link>
                )}
                {usable.length > 0 && owner && filter.find && (
                  <button
                    className="chip"
                    onClick={() => {
                      setSelecting(true);
                      selectAll();
                    }}
                  >
                    Put together
                  </button>
                )}
                {owner && collection && (
                  <button className="chip" onClick={() => setEditing(true)}>
                    Edit
                  </button>
                )}
              </div>
            )}
          </div>
        )}
        {items && looking && <Loading label="Looking" />}
        {items && filter.find && !looking && !visible.length && (
          <Empty title={`Nothing found for “${filter.find}”`}>
            <p className="muted">
              {!owner
                ? "Names, days and files can be searched here. Only the trip owner can search by what photos show."
                : !searchable
                  ? "Only names, days and files were searched. To find it by what photos show, turn that on in the search."
                  : summary !== `“${filter.find}”`
                    ? `None of the best matches fit the other filters: ${summary}.`
                    : "No photo looks much like it. It can be wrong, so you can still see what comes closest."}
            </p>
            <div className="actions">
              {more && <Button onClick={showMore}>{filter.more ? "Look further" : "Show the closest"}</Button>}
              <Button kind="primary" onClick={() => setSearching(true)}>
                {owner && !searchable ? "Search what photos show" : "Search again"}
              </Button>
              <Button kind="text" onClick={clear}>
                Show everything
              </Button>
            </div>
          </Empty>
        )}
        {items && !filter.find && !visible.length && (
          <Empty title={items.length ? "Nothing matches these filters" : "No photos yet"}>
            {items.length > 0 && (
              <>
                <p className="muted">{summary}</p>
                <Button kind="primary" onClick={clear}>
                  Clear filters
                </Button>
              </>
            )}
          </Empty>
        )}
        {/* The tiles inside are buttons. This only gathers their clicks. */}
        {items && (
          <div ref={list} onClick={press} className={styles.photos} data-square={tiles.square || undefined} style={tiles.style}>
            {days.map(({ day, title, items: shots }, i) => (
              <Day
                key={`${day}-${i}`}
                day={day}
                title={title || partsOf(shots) || shortDay(day, true)}
                about={title ? (filter.order === "best" ? "Best match first. Some won't match." : "Every day together") : `${partsOf(shots) ? shortDay(day, true) : dayName(day)}, ${number(shots.length)}`}
                items={shots}
                me={me.id}
                review={review}
                moving={drawn.length <= FEW}
                width={width}
                row={SIZES[tiles.size]}
                square={tiles.square}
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
        )}
        {filter.find && !looking && visible.length > 0 && (more || unseen > 0) && (
          <div className={styles.further}>
            {unseen > 0 && (
              <p className="muted small">
                {count(unseen, "photo wasn't", "photos weren't")} looked at yet.{" "}
                <Button kind="text" onClick={again}>
                  Search again
                </Button>
              </p>
            )}
            {more && <Button onClick={showMore}>Show more</Button>}
          </div>
        )}
      </Page>

      {items && !selecting && (
        <section className={styles.tabs} aria-label="What shows">
          {history.length > 0 && (
            <button className={`chip ${styles.undo}`} aria-keyshortcuts="z"
              onClick={(e) => {
                release(e);
                undo();
              }}
            >
              <UndoIcon />
              Undo
            </button>
          )}
          <IconButton className={`over ${styles.search}`} aria-label="Search" aria-keyshortcuts="/" onClick={() => setSearching(true)}>
            <SearchIcon />
          </IconButton>
          <ChoiceTabs items={items} filter={filter} viewer={viewer} change={change} />
        </section>
      )}
      {dressing && picked.length > 0 && <LookPicker trip={id} items={picked} usual={trip?.look ?? null} onClose={() => setDressing(false)} onDone={() => setSelected(new Set())} />}
      {adjusting && photosPicked.length > 0 && <PhotoEdit trip={id} items={photosPicked} onClose={() => setAdjusting(false)} onDone={() => setSelected(new Set())} />}
      {collecting && <CollectionPicker trip={id} items={picked} collections={trip?.collections ?? []} usual={filter.find} onClose={() => setCollecting(false)} onDone={() => setSelected(new Set())} />}
      {editing && collection && <CollectionEdit trip={id} collection={collection.id} onClose={() => setEditing(false)} onRemoved={() => change(() => ({ set: [] }))} />}
      {searching && trip && items && <Search trip={trip} items={items} filter={filter} change={change} reload={() => Promise.all([reloadTrip(), reload()])} onClose={() => setSearching(false)} />}
      {placing && <PartPicker trip={id} items={picked} parts={trip?.parts ?? []} onClose={() => setPlacing(false)} onDone={() => setSelected(new Set())} />}

      {selecting && (
        <section ref={bar} className={styles.bar} aria-label="Selected photos">
          <div>
            <p role="status">
              {picked.length || !bulk
                ? `${number(picked.length)} selected`
                : !bulk.steps.length
                  ? "Nothing needed changing"
                  : bulk.choice
                    ? `${count(bulk.steps.length, "item")} marked ${CHOICES[bulk.choice].label}`
                    : `${count(bulk.steps.length, "item")} cleared`}
            </p>
            {!!bulk?.steps.length && !picked.length && (
              <Button kind="text" onClick={undo} aria-keyshortcuts="z">
                Undo
              </Button>
            )}
            {picked.length > 0 && (
              <div className={`panel ${styles.tools}`}>
                {owner && (
                  <Button kind="text" onClick={() => setCollecting(true)}>
                    Collection
                  </Button>
                )}
                {owner && (
                  <Button kind="text" onClick={() => setPlacing(true)}>
                    Part
                  </Button>
                )}
                {owner && (
                  <Button kind="text" onClick={() => setDressing(true)}>
                    Look
                  </Button>
                )}
                {owner && photosPicked.length > 0 && (
                  <Button kind="text" onClick={() => setAdjusting(true)}>
                    Edit
                  </Button>
                )}
                {picked.some((m) => decision(m, me.id)) && (
                  <Button kind="text" onClick={() => apply(null)}>
                    Clear choice
                  </Button>
                )}
                {picked.some((m) => m.guessed || held.has(m.id)) && (
                  <Button kind="text" onClick={() => turnPicked(0)}>
                    Confirm rotation
                  </Button>
                )}
                {picked.some((m) => m.kind === "photo") && <TurnButtons what="photos" onTurn={turnPicked} />}
              </div>
            )}
            {!picked.length && !bulk && usable.length > 0 && (
              <Button kind="text" onClick={selectAll}>
                Select all {number(usable.length)}
              </Button>
            )}
          </div>
          <ChoiceBar onChoose={apply} disabled={!picked.length} keys="numbers" />
        </section>
      )}

      <AnimatePresence>
        {filtering && items && (
          <FilterPanel
            items={items}
            filter={filter}
            viewer={viewer}
            split={split}
            sources={trip?.sources ?? []}
            people={trip?.who ?? []}
            parts={trip?.parts ?? []}
            collections={trip?.collections ?? []}
            found={visible.length}
            change={change}
            atRest={!summary}
            onClear={clear}
            onClose={() => setFiltering(false)}
          >
            <Facet name="Photos">
              <div className={styles.view}>
                <Segmented
                  label="Shape in the grid"
                  value={tiles.square ? "square" : "whole"}
                  onChange={(shape) => tiles.setSquare(shape === "square")}
                  options={[
                    { value: "whole", label: "Whole" },
                    { value: "square", label: "Squares" },
                  ]}
                />
                <IconButton className="over" aria-label="Smaller photos" aria-keyshortcuts="-" disabled={tiles.size === 0} onClick={pressed(() => tiles.resize(-1))}>
                  <SmallerIcon />
                </IconButton>
                <IconButton className="over" aria-label="Larger photos" aria-keyshortcuts="+" disabled={tiles.size === SIZES.length - 1} onClick={pressed(() => tiles.resize(1))}>
                  <LargerIcon />
                </IconButton>
              </div>
            </Facet>
          </FilterPanel>
        )}
      </AnimatePresence>

      {shown && (
        <Detail
          mappable={owner && !!items?.some((m) => m.place)}
          trip={id}
          look={trip?.look ?? null}
          owner={owner}
          item={shown}
          choice={decision(shown, me.id)}
          name={photoName(shown, trip)}
          others={opinions(shown, me.id).map(([person, c]) => `${nameOf(person)}: ${CHOICES[c].label}`)}
          place={path.length > 1 && step >= 0 ? `${number(step + 1)} of ${number(path.length)}` : ""}
          onTurn={(turns) => void turn([shown.id], turns)}
          before={byId.get(path[step - 1])}
          after={byId.get(path[step + 1])}
          first={step <= 0}
          last={step === path.length - 1}
          onStep={stepBy}
          onChoose={(choice) => chooseOpen(shown, choice)}
          onUndo={undo}
          canUndo={!!history.at(-1)?.open}
          onConfirmTurn={() => void confirmTurn(shown.id)}
          onClose={close}
        />
      )}
    </div>
  );
}

type DetailProps = {
  /** Something in the trip says where it was taken, so a map can help the owner. */
  mappable: boolean;
  trip: number;
  /** What the trip has, for the owner. */
  look: PickedLook | null;
  owner: boolean;
  item: Item;
  /** What it's called for someone who can't see it. */
  name: string;
  choice: Choice | null;
  others: string[];
  place: string;
  onTurn: (turns: 1 | 3) => void;
  /** The ones at its sides. */
  before?: Item;
  after?: Item;
  first: boolean;
  last: boolean;
  onStep: (by: number) => void;
  onChoose: (choice: Choice) => void;
  onUndo: () => void;
  canUndo: boolean;
  onConfirmTurn: () => void;
  onClose: () => void;
};

function Detail({ trip, look, owner, mappable, item, name, choice, others, place, onTurn, before, after, first, last, onStep, onChoose, onUndo, canUndo, onConfirmTurn, onClose }: DetailProps) {
  const view = useLiveView();
  const [framing, setFraming] = useState(false);
  const [mapping, setMapping] = useState(false);
  const [looking, setLooking] = useState(false);
  const [editing, setEditing] = useState(false);
  const [opening, setOpening] = useState(false);
  useLayoutEffect(() => view.set(WHOLE), [item.id, view]);
  const told = useRef(item.id);
  const tell = useEffectEvent(() => say([name, choice ? CHOICES[choice].label : "not sorted", place].filter(Boolean).join(", ")));
  useEffect(() => {
    if (told.current === item.id) return;
    told.current = item.id;
    tell();
    // At either end, the button that got there can't be pressed anymore.
    land();
  }, [item.id]);
  const turnIt = (turns: 1 | 3) => {
    view.set(WHOLE);
    onTurn(turns);
  };
  const turnable = item.kind === "photo" && !item.error;

  useKeys((e) => {
    if (framing || mapping || looking || editing || opening) return;
    if (isUndo(e)) {
      if (canUndo) onUndo();
    } else if (hasModifier(e)) return;
    else if (e.key === "ArrowLeft") onStep(-1);
    else if (e.key === "ArrowRight") onStep(1);
    else if (e.key === " " && item.kind === "photo") toggleZoom(view);
    else if (numberChoice(e.key) && !item.error && !e.repeat) onChoose(numberChoice(e.key)!);
    else if (e.key.toLowerCase() === "r" && turnable) turnIt(e.shiftKey ? 3 : 1);
    else return;
    e.preventDefault();
  }, true);

  if (framing) return <FramePicker trip={trip} item={item} onClose={() => setFraming(false)} />;
  if (looking) return <LookPicker trip={trip} items={[item]} usual={look} onClose={() => setLooking(false)} />;
  if (editing) return <PhotoEdit trip={trip} items={[item]} onClose={() => setEditing(false)} />;
  if (opening) return <OpenIn item={item} onClose={() => setOpening(false)} />;
  if (mapping) return <PhotoMap trip={trip} item={item} onClose={() => setMapping(false)} />;
  return (
    <Dialog title={item.file} onClose={onClose} full color={item.color}>
      <div className={styles.detail}>
        <header>
          <IconButton className="over" onClick={onClose} aria-label="Close" data-autofocus>
            <CloseIcon />
          </IconButton>
          <p className={styles.name}>
            <span>{item.file}</span>
            <span className="muted">{[!item.error && clock(item.taken), place].filter(Boolean).join(", ")}</span>
          </p>
          <div className="panel">
            <Download item={item} />
            <IconButton onClick={() => onStep(-1)} disabled={first} aria-label="Previous">
              <BackIcon />
            </IconButton>
            <IconButton onClick={() => onStep(1)} disabled={last} aria-label="Next">
              <NextIcon />
            </IconButton>
          </div>
        </header>
        <div className={styles.large}>
          <Slides item={item} name={name} before={before} after={after} view={view} onStep={onStep} />
          {turnable && <TurnButtons onTurn={turnIt} over="corners" />}
        </div>
        <ChoiceBar value={choice} onChoose={onChoose} onUndo={onUndo} canUndo={canUndo} disabled={!!item.error} keys="numbers" />
        <p className={`muted small ${styles.help}`}>
          {others.length > 0 && <span>{others.join(", ")}. </span>}
          {owner && item.live && (
            <Button kind="text" onClick={() => setFraming(true)}>
              Choose frame
            </Button>
          )}{" "}
          {owner && !item.error && (
            <Button kind="text" onClick={() => setLooking(true)}>
              Look
            </Button>
          )}{" "}
          {owner && turnable && (
            <Button kind="text" onClick={() => setEditing(true)}>
              Edit
            </Button>
          )}{" "}
          {owner && (
            <Button kind="text" onClick={() => setOpening(true)}>
              {item.kind === "photo" ? "Open in" : "Show in Finder"}
            </Button>
          )}{" "}
          {mappable && !item.error && (
            <Button kind="text" onClick={() => setMapping(true)}>
              {item.place ? "Where it was" : "Where it may have been"}
            </Button>
          )}{" "}
          {owner && !item.error && item.taken && (
            <ButtonLink kind="text" href={`/trips/${trip}/clock?photo=${item.id}`}>
              Wrong time
            </ButtonLink>
          )}{" "}
          {item.unsure && (
            <Button kind="text" onClick={pressed(onConfirmTurn)}>
              Confirm rotation
            </Button>
          )}{" "}
          {!!item.shift && `Its camera said ${clock(saidAt(item))}. `}
          {item.state === "away" && "Its original is only on a drive now. The Finish page says which one. "}
          {item.state === "rejected"
            ? choice === "reject"
              ? "This one is in the Rejects folder. Change your choice and finish again to bring it back."
              : "This one stays in the Rejects folder until you finish again."
            : choice
              ? "Tap your choice again to clear it."
              : ""}
        </p>
      </div>
    </Dialog>
  );
}
