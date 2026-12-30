"use client";

import Link from "next/link";
import { AnimatePresence } from "motion/react";
import { useDeferredValue, useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { SaveStatus, tellStood, useSession } from "@/components/App";
import { ChoiceBar, pressed, release } from "@/components/ChoiceBar";
import { ContactStrip } from "@/components/ContactStrip";
import { Download } from "@/components/Download";
import { FilterPanel } from "@/components/FilterPanel";
import { FramePicker } from "@/components/FramePicker";
import { BackIcon, ChoiceIcon, CloseIcon, FillIcon, FilterIcon, FitIcon, SoundIcon, UndoIcon } from "@/components/Icons";
import { Lesson, useLesson } from "@/components/Lesson";
import { toggleZoom } from "@/components/Photo";
import { Kept } from "@/components/Kept";
import { Empty, ErrorNote, Landing, Loading } from "@/components/States";
import { EXIT_TIME, SwipeCard, togglePlay } from "@/components/SwipeCard";
import { TurnButtons } from "@/components/TurnButtons";
import { Ground } from "@/components/Ground";
import { Button, ButtonLink, IconButton, IconLink, NextLink } from "@/components/ui";
import { api, fileUrl, type Choice, type Item } from "@/lib/api";
import { toneStyle } from "@/lib/color";
import * as decks from "@/lib/deck";
import { applyFilter, describeFilter, filterQuery, orderOf, similarGroups, TO_SORT, type Filter } from "@/lib/filter";
import { count, number, shortDay } from "@/lib/format";
import { useBeside, useFill } from "@/lib/fit";
import { hasModifier, isUndo, nameOf, useFilter, useFound, useKeys, useMedia, useReloadAfterJobs, useSize, useTitle, useTrip, useTripId, useTurn } from "@/lib/hooks";
import { CHOICES, choosing, countChoices, dayOf, decision, isKept, opinions, photoName, undoing, untouched, type Step as Made } from "@/lib/media";
import { nextSteps, stateOf, type Step as Next } from "@/lib/next";
import { land } from "@/lib/focus";
import { pictureOf } from "@/lib/picture";
import { Preloader, type Want } from "@/lib/preload";
import { say } from "@/lib/say";
import { collectSettled, type Settled } from "@/lib/sets";
import { KEYS } from "@/lib/swipe";
import { taken, useAway } from "@/lib/taken";
import { useLiveView } from "@/lib/view";
import { canFill, WHOLE } from "@/lib/zoom";
import styles from "./sort.module.css";

const AHEAD = 6;
const THUMBS_AHEAD = 12;
/** Between a whole photo and the controls. */
const GAP = 8;
/** Below a photo on a Mac, for the strip. */
const STRIP = 36;
const NOTHING: Item[] = [];
const NONE: number[] = [];

type Turned = { id: number; guessed: boolean; turns: number };
type Step = Made | Settled;
type Card = { item: Item; role: "current" | "next" | "leaving"; toward?: Choice };

export default function SortPage() {
  const id = useTripId();
  const base = `/trips/${id}`;
  const { me, owner, notify, queue } = useSession();
  const { trip, busy } = useTrip(id);
  const [hold, setHold] = useState<number[]>([]);
  const { items, byId, groups, split, others, error, reload, changeAll } = useMedia(id, hold);
  useReloadAfterJobs(trip, reload);
  useTitle(trip ? `Sort ${trip.name}` : "Sort");

  const { filter, change, query, write } = useFilter(`${base}/sort`, TO_SORT);
  const key = filterQuery(filter, TO_SORT);
  const { turn, turnNeighbors, held: turnedHere } = useTurn(id, filter.unsure ? key : null);
  const { found, looking } = useFound(id, filter.find, trip?.ready);
  const viewer = useMemo(() => ({ me: me.id, similar: similarGroups(items ?? NOTHING), held: turnedHere, found }), [me.id, items, turnedHere, found]);
  const readable = useMemo(() => (items ?? NOTHING).filter((m) => !m.error), [items]);
  const matching = useMemo(() => applyFilter(readable, filter, viewer), [readable, filter, viewer]);

  const [deck, setDeck] = useState<decks.Deck>();
  const [keep, setKeep] = useState<Item>();
  if (items && !looking && deck?.filter !== key && (!split || others)) {
    // The address holds the photo someone left from, to compare it with similar ones.
    const left = byId.get(Number(new URLSearchParams(query).get("at")));
    setDeck(decks.newDeck(key, matching, me.id, deck ? keep : left, split ? others : undefined));
  }
  const order = useMemo(() => orderOf(filter, found), [filter, found]);
  const cards = useMemo(() => (deck && !looking ? decks.deal(matching, deck, me.id, order, byId, split ? others : undefined) : NOTHING), [matching, deck, looking, me.id, order, byId, split, others]);
  const current = cards[0] as Item | undefined;
  if (deck && current && !deck.back && deck.from?.id !== current.id) setDeck({ ...deck, from: current });
  const held = split && deck ? decks.holding(cards, deck, me.id, byId, AHEAD) : NONE;
  if (held.join() !== hold.join()) setHold(held);

  // The decision a photo had when it came on screen. A choice may only replace that one.
  const [front, setFront] = useState<{ id: number; tag?: string }>();
  if (current && front?.id !== current.id) setFront({ id: current.id, tag: current.decided?.tag });
  const overtaken = current?.decided && front?.id === current.id && current.decided.by !== me.id && current.decided.tag !== front.tag ? current.decided : undefined;

  const [history, setHistory] = useState<Step[]>([]);
  // A phone closes pages it needs the memory of. Without the Mac, what was chosen since is all still here, so it can still be undone.
  const away = useAway();
  const [resumed, setResumed] = useState(false);
  if (items && !resumed) {
    setResumed(true);
    if (away) setHistory(queue.made().filter((s) => byId.has(s.id)));
  }
  const [leaving, setLeaving] = useState<{ item: Item; choice: Choice }[]>([]);
  const [hint, setHint] = useState<Choice | null>(null);
  const view = useLiveView();
  const [sound, setSound] = useState(false);
  const [filtering, setFiltering] = useState(false);
  const [turned, setTurned] = useState<Turned>();
  const [aim, setAim] = useState<number>();
  const [framing, setFraming] = useState<number>();
  const lesson = useLesson();
  const [fill, toggleFill] = useFill();
  const [screen, top, side, bottom] = [useRef<HTMLDivElement>(null), useRef<HTMLElement>(null), useRef<HTMLDivElement>(null), useRef<HTMLDivElement>(null)];
  const [stage, above, column, below] = [useSize(screen), useSize(top), useSize(side), useSize(bottom)];
  // Upright, the photo sits between what's above and the choices, and only the round buttons are over its corners. Otherwise the controls stand beside it.
  const beside = useBeside();
  const insets = beside ? { top: 0, right: column.w, bottom: beside === "mac" ? STRIP : 0, left: 0 } : { top: above.h && above.h + GAP, right: 0, bottom: below.h && below.h + GAP, left: 0 };
  const fills = (item: Item) => fill && canFill(item, stage);
  // Whatever comes on screen starts whole.
  useLayoutEffect(() => view.set(WHOLE), [current?.id, view]);

  const [preloader] = useState(() => new Preloader());
  const last = history.at(-1);
  const before = last && !("group" in last) ? byId.get(last.id) : undefined;
  useEffect(() => {
    // The one on screen first, then the next. Thumbnails are tiny, so they run further ahead.
    const wanted = cards.slice(0, 1 + THUMBS_AHEAD).flatMap((m, i): Want[] => [{ source: { src: fileUrl(m, "thumb") } }, ...(i <= AHEAD ? [{ source: pictureOf(m), large: true }] : [])]);
    preloader.want(wanted, before && [pictureOf(before).src, fileUrl(before, "thumb")]);
  }, [preloader, cards, before]);

  // Runs again each time this page comes back, which may be after settling a set of similar shots.
  useEffect(() => collectSettled(id, (set) => setHistory((all) => [...all, set])), [id]);

  function choose(choice: Choice) {
    if (!current || !deck) return;
    // It has to be on this phone before the card leaves, because nothing else has it.
    if (taken() && !queue.lasts()) return notify("This phone is full, so it can't keep another choice. Make some room on it, then go on.");
    const item = current;
    const { step, change } = choosing(item, me.id, choice, front?.tag);
    setLeaving((all) => [...all.filter((l) => l.item.id !== item.id), { item, choice }]);
    setTimeout(() => setLeaving((all) => all.filter((l) => l.item.id !== item.id)), EXIT_TIME);
    setTurned(undefined);
    setHint(null);
    view.set(WHOLE);
    setDeck(decks.choose(deck, item.id, cards[1]));
    lesson.finish();
    // Someone else was first, so this only moves on.
    if (overtaken) return;
    setHistory((all) => [...all, step]);
    changeAll([{ id: item.id, change }]);
  }

  function undo() {
    const last = history.at(-1);
    if (!last || !deck) return;
    setHistory(history.slice(0, -1));
    setTurned(undefined);
    view.set(WHOLE);
    if ("group" in last) return void undoSet(last);
    const item = byId.get(last.id);
    const change = undoing(last);
    changeAll([{ id: last.id, change }]);
    if (item?.decided && !untouched(item, last)) return notify(tellStood([{ change, decided: item.decided }]));
    setLeaving((all) => all.filter((l) => l.item.id !== last.id));
    setDeck(decks.takeBack(deck, last.id, last.choice ?? undefined, current));
  }

  async function undoSet(set: Settled) {
    try {
      await api(`trips/${id}/groups/${set.group}`, { undo: set.undo }, { timeout: 15000 });
    } catch (e) {
      setHistory((all) => [...all, set]);
      return notify(e);
    }
    await reload();
    setDeck((d) => d && decks.takeBack(d, set.at, undefined, current));
  }

  function jump(at: number, toward: -1 | 0 | 1 = 0) {
    const to = decks.stop(readable, cards, at, toward);
    if (!to || !deck || to.id === current?.id) return;
    setTurned(undefined);
    view.set(WHOLE);
    setDeck({ ...deck, from: to, back: undefined });
  }

  const narrow = (changes: (now: Filter) => Partial<Filter>) => {
    setKeep(current);
    change(changes);
  };
  const clear = () => narrow((now) => ({ ...TO_SORT, order: now.order }));

  async function rotate(turns: 1 | 3) {
    if (current?.kind !== "photo") return;
    const { id: mediaId, guessed } = current;
    view.set(WHOLE);
    setTurned((t) => (t?.id === mediaId ? { ...t, turns: t.turns + turns } : { id: mediaId, guessed, turns }));
    const back = (t?: Turned) => (t?.id === mediaId && t.turns > turns ? { ...t, turns: t.turns - turns } : undefined);
    if (!(await turn([mediaId], turns))) setTurned(back);
  }

  async function fixNext({ id: mediaId, turns }: Turned) {
    setTurned(undefined);
    const changed = await turnNeighbors(mediaId, turns % 4, filter.order === "newest");
    if (changed !== undefined) notify(changed ? `Turned ${count(changed, "more photo")}` : "No other photos needed turning");
  }

  const zoomOrLearn = () => {
    if (lesson.open) lesson.finish();
    else if (current) toggleZoom(view);
  };

  useKeys((e) => {
    if (isUndo(e)) {
      e.preventDefault();
      undo();
      return;
    }
    if (hasModifier(e)) return;
    const learning = lesson.open;
    lesson.finish();
    const choice = KEYS[e.key];
    if (choice) {
      e.preventDefault();
      if (!e.repeat) choose(choice);
    } else if (e.key === " ") {
      e.preventDefault();
      if (e.repeat) return;
      if (learning) return;
      if (current?.kind === "photo") zoomOrLearn();
      else togglePlay(document.querySelector<HTMLVideoElement>("[data-testid=card] video"));
    } else if (e.key === "Escape") {
      if (view.get() !== WHOLE) view.set(WHOLE);
      else setFiltering(false);
    } else if (e.key.toLowerCase() === "r" && !e.repeat) void rotate(e.shiftKey ? 3 : 1);
    else if (e.key.toLowerCase() === "f") setFiltering(!filtering);
  });

  // The next photo goes first, and the color around it follows right after.
  const tone = useDeferredValue(current?.color ?? trip?.color);
  const counts = useMemo(() => countChoices(readable, me.id), [readable, me.id]);
  const stack: Card[] = [
    ...cards.slice(0, 2).map((item, i): Card => ({ item, role: i ? "next" : "current", toward: !i && deck?.back?.id === item.id ? deck.back.choice : undefined })),
    ...leaving.filter((l) => l.item.id !== current?.id && l.item.id !== cards[1]?.id).map(({ item, choice }): Card => ({ item, role: "leaving", toward: choice })),
  ].sort((a, b) => a.item.id - b.item.id);

  const similar = current && current.group !== null ? readable.filter((m) => m.group === current.group).length : 0;
  const offerFix = turned && turned.id === current?.id && turned.guessed && turned.turns % 4 !== 0;
  const placeOf = (at: number) => `${shortDay(dayOf(readable[at]), true)}, ${number(at + 1)} of ${number(readable.length)}`;
  const summary = key.replace(/&?order=\w+/, "") ? describeFilter(filter, trip?.sources, trip?.who, trip?.parts, trip?.collections) || "Everything" : "";
  const part = current && trip?.parts.find((p) => p.id === current.part)?.name;

  // The lesson comes first, and someone else's choice shouldn't be the first thing a new person sees.
  const said = current && !overtaken && !lesson.open ? opinions(current, me.id).map(([person, choice]) => ({ name: nameOf(person), choice })) : [];
  const told = useRef({ id: current?.id, steps: 0 });
  const tell = useEffectEvent(() => {
    const was = told.current;
    told.current = { id: current?.id, steps: history.length };
    // The first one is on the page already, and the strip says itself where it goes.
    if (!was.id || was.id === current?.id || document.activeElement?.role === "slider") return;
    const made = history.at(-1);
    const what = history.length < was.steps ? "Undone" : history.length > was.steps && made && !("group" in made) && made.choice && CHOICES[made.choice].label;
    const about = current ? [photoName(current, trip, false), current.soft && "may be blurry", similar > 1 && `${similar} similar`, ...said.map(({ name, choice }) => `${name} chose ${CHOICES[choice].label}`)].filter(Boolean).join(", ") : "That was the last one";
    say([what, about].filter(Boolean).join(". ") + ".");
  });
  useEffect(() => {
    tell();
    // Undo can't be pressed anymore once everything is undone.
    land(bottom.current?.querySelector<HTMLElement>("[data-choice]"));
  }, [current?.id, history.length, bottom]);

  /** Nothing to choose for, so the choices go away. */
  const done = items ? !!deck && !current && !looking : !!error;
  const notes = current && !lesson.open && (
    <div className={styles.notes}>
      {offerFix && (
        <button className="chip" onClick={() => void fixNext(turned)}>
          {filter.order === "newest" ? "Also fix the ones before it" : "Also fix the next photos"}
        </button>
      )}
      {!offerFix && current.unsure && (
        <button className="chip" onClick={pressed(() => void turn([current.id], 0))}>
          Confirm rotation
        </button>
      )}
      {!offerFix && current.soft && <span className="chip">May be blurry</span>}
      {!offerFix && similar > 1 && (
        <Link className="chip" href={`${base}/duplicates?group=${current.group}&from=sort`} prefetch={false} onClick={() => write([key, `at=${current.id}`].filter(Boolean).join("&"))}>
          {similar} similar
        </Link>
      )}
      {!offerFix && owner && current.live && (
        <button className="chip" onClick={pressed(() => setFraming(current.id))}>
          Choose frame
        </button>
      )}
      {said.map(({ name, choice }) => (
        <p key={name} className="visually-hidden">
          {name}: {CHOICES[choice].label}
        </p>
      ))}
    </div>
  );

  return (
    <main className={styles.screen} data-tone data-ground="photo" data-panel={filtering || undefined} style={{ ...toneStyle(tone), "--clear-top": `${insets.top}px`, "--clear-right": `${insets.right}px`, "--clear-bottom": `${insets.bottom}px` } as CSSProperties}>
      <h1 className="visually-hidden">Sort {trip?.name}</h1>
      <header ref={top} className={styles.top}>
        <IconLink className="over" href={base} aria-label="Back to trip">
          <BackIcon />
        </IconLink>
        <div className={styles.where}>
          <div className={styles.said}>
            {summary ? (
              <>
                <p>{summary}</p>
                <p>{number(cards.length)} left</p>
              </>
            ) : (
              items && (
                <>
                  <p>{part ?? (current && shortDay(dayOf(current), true))}</p>
                  <p>
                    {number(counts.total - counts.todo)} of {number(counts.total)} sorted
                  </p>
                </>
              )
            )}
            <SaveStatus />
          </div>
          {summary && (
            <IconButton aria-label="Clear filters" onClick={clear}>
              <CloseIcon />
            </IconButton>
          )}
          {readable.length > 0 && (
            <ContactStrip
              className={styles.strip}
              items={readable}
              me={me.id}
              currentId={current?.id ?? -1}
              label={current ? placeOf(readable.indexOf(current)) : `${number(readable.length)} in the trip`}
              onJump={current && jump}
              onAim={setAim}
            />
          )}
        </div>
        {beside === "mac" && notes}
        <IconButton
          className={`over ${styles.filter}`}
          aria-label="Filters"
          aria-expanded={filtering}
          aria-keyshortcuts="f"
          onClick={(e) => {
            release(e);
            setFiltering(!filtering);
          }}
        >
          <FilterIcon />
        </IconButton>
      </header>

      <div ref={screen} className={styles.stage}>
        <Ground color={tone} />
        <span className={styles.wash} data-choice={(!overtaken && hint) || undefined} aria-hidden="true" />
        {stack.map(({ item, role, toward }) => (
          <SwipeCard key={item.id} item={item} role={role} toward={toward} view={view} stage={stage} insets={insets} fill={fills(item)} name={photoName(item, trip)} sound={sound} onSound={setSound} onChoose={choose} onHint={setHint} onZoom={zoomOrLearn} />
        ))}
        {aim !== undefined && readable[aim] && (
          <p className={styles.hint} data-testid="aim">
            {placeOf(aim)}
          </p>
        )}
        {hint && !overtaken && (
          <p className={styles.hint} data-choice={hint} data-testid="hint">
            <ChoiceIcon choice={hint} />
            {CHOICES[hint].label}
          </p>
        )}
        {overtaken && (
          <p className={styles.hint} role="status" data-choice={overtaken.choice} data-testid="overtaken">
            <ChoiceIcon choice={overtaken.choice} />
            {nameOf(overtaken.by)} chose {CHOICES[overtaken.choice].label}. Swipe to go on.
          </p>
        )}
        {lesson.open && current && !filtering && <Lesson onClose={lesson.finish} />}
        {!items && (error ? <ErrorNote error={error} retry={reload} /> : <Loading label="Loading photos" />)}
        {items && looking && <Loading label="Looking" />}
        {items && deck && !current && !looking && (
          <End
            base={base}
            items={readable}
            me={me.id}
            summary={summary}
            passed={deck.passed.size}
            total={counts.total}
            todo={counts.todo}
            busy={busy}
            owner={owner}
            elsewhere={split && !summary ? readable.filter((m) => !m.decided && !(owner && m.stuck)).length : 0}
            steps={nextSteps({ ...stateOf({ items, groups: groups!, me: me.id, owner, split, trip }), counts: { ...counts, todo: 0 } })}
            onClear={clear}
            onAgain={() => setDeck({ filter: key, passed: new Set() })}
          />
        )}
      </div>

      {/* From the top down: what's rarely needed, then undo, then the choices, which are always the nearest to a thumb. */}
      <div ref={side} className={styles.controls} data-done={done || undefined}>
        <div className={styles.tools}>
          {current?.kind === "photo" && !lesson.open && <TurnButtons onTurn={(turns) => void rotate(turns)} over="together" />}
          <span />
          <div className="panel">
            {current && canFill(current, stage) && (
              <IconButton className="over" aria-label={fill ? "Show the whole photo" : "Fill the screen"} onClick={pressed(toggleFill)}>
                {fill ? <FitIcon /> : <FillIcon />}
              </IconButton>
            )}
            {current?.kind === "video" && (
              <IconButton
                className="over"
                aria-label={sound ? "Turn sound off" : "Turn sound on"}
                aria-pressed={sound}
                onClick={(e) => {
                  release(e);
                  setSound(!sound);
                }}
              >
                <SoundIcon on={sound} />
              </IconButton>
            )}
            {current && <Download item={current} />}
          </div>
        </div>
        <div ref={bottom} className={styles.bottom}>
          <div className={styles.back}>
            <button className={`chip ${styles.undo}`} aria-keyshortcuts="z" disabled={!history.length} onClick={pressed(undo)}>
              <UndoIcon />
              Undo
            </button>
            {beside !== "mac" && notes}
          </div>
          {!done && <ChoiceBar pad value={current ? decision(current, me.id) : null} onChoose={choose} disabled={!current} keys="arrows" hint={overtaken ? null : hint} others={said} />}
        </div>
      </div>

      {framing !== undefined && byId.has(framing) && <FramePicker trip={id} item={byId.get(framing)!} onClose={() => setFraming(undefined)} />}

      <AnimatePresence>
        {filtering && items && (
          <FilterPanel
            items={readable}
            filter={filter}
            viewer={viewer}
            split={split}
            sources={trip?.sources ?? []}
            people={trip?.who ?? []}
            parts={trip?.parts ?? []}
            collections={trip?.collections ?? []}
            found={cards.length}
            change={narrow}
            atRest={!summary}
            onClear={clear}
            onClose={() => setFiltering(false)}
          />
        )}
      </AnimatePresence>
    </main>
  );
}

type EndProps = {
  base: string;
  items: Item[];
  me: number;
  summary: string;
  passed: number;
  total: number;
  todo: number;
  busy: boolean;
  owner: boolean;
  /** Photos of a split deck that wait for someone else. */
  elsewhere: number;
  steps: Next[];
  onClear: () => void;
  onAgain: () => void;
};

function End({ base, items, me, summary, passed, total, todo, busy, owner, elsewhere, steps, onClear, onAgain }: EndProps) {
  if (!total)
    return (
      <Empty title={busy ? "Getting your photos ready" : "No photos yet"}>
        <p className="muted">{busy ? "The first ones show up here in a moment." : "Photos show up here once they're added to the trip."}</p>
        {owner && !busy && (
          <ButtonLink kind="primary" big href={`${base}/add`}>
            Add photos
          </ButtonLink>
        )}
      </Empty>
    );
  if (summary && !passed)
    return (
      <Empty title="Nothing matches these filters">
        <p className="muted">{summary}</p>
        <Button kind="primary" big onClick={onClear}>
          Clear filters
        </Button>
      </Empty>
    );
  if (summary)
    return (
      <Empty title="That's everything with these filters">
        <p className="muted">{summary}</p>
        <Button kind="primary" big onClick={onClear}>
          {todo ? `Go to the ${number(todo)} left to sort` : "Clear filters"}
        </Button>
        <Button onClick={onAgain}>Go through them again</Button>
      </Empty>
    );
  const kept = items.filter((m) => isKept(decision(m, me)));
  const [next, ...later] = steps;
  return (
    <div className={styles.end}>
      <Kept items={kept} me={me} className={styles.kept} />
      <div>
        <Landing className="display">{elsewhere ? "Nothing left for you right now" : "All sorted"}</Landing>
        <p>
          {elsewhere
            ? `${count(elsewhere, "photo is", "photos are")} with someone else. Any they let go of show up here.`
            : busy
              ? "More photos are still being added."
              : `You're keeping ${number(kept.length)} of ${number(total)}.`}
        </p>
        <div className={styles.steps}>
          {next && (
            <NextLink href={`${base}/${next.href}`} left={next.left}>
              {next.label}
            </NextLink>
          )}
          <div className="panel column">
            {later.map(({ href, label }) => (
              <ButtonLink key={href} href={`${base}/${href}`}>
                {label}
              </ButtonLink>
            ))}
            <ButtonLink href={`${base}/grid`}>See everything in the grid</ButtonLink>
          </div>
        </div>
      </div>
    </div>
  );
}
