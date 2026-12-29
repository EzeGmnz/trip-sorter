"use client";

import Link from "next/link";
import { AnimatePresence } from "motion/react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { SaveStatus, tellStood, useSession } from "@/components/App";
import { Backdrop } from "@/components/Backdrop";
import { ChoiceBar, pressed, release } from "@/components/ChoiceBar";
import { ContactStrip } from "@/components/ContactStrip";
import { Download } from "@/components/Download";
import { FilterPanel } from "@/components/FilterPanel";
import { FramePicker } from "@/components/FramePicker";
import { BackIcon, ChoiceIcon, CloseIcon, FillIcon, FilterIcon, FitIcon, SoundIcon, UndoIcon } from "@/components/Icons";
import { Lesson, useLesson } from "@/components/Lesson";
import { toggleZoom } from "@/components/Photo";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { EXIT_TIME, SwipeCard, togglePlay } from "@/components/SwipeCard";
import { TurnButtons } from "@/components/TurnButtons";
import { Button, ButtonLink, IconButton, IconLink } from "@/components/ui";
import { api, fileUrl, type Choice, type Item } from "@/lib/api";
import * as decks from "@/lib/deck";
import { applyFilter, describeFilter, filterQuery, similarGroups, TO_SORT, type Filter } from "@/lib/filter";
import { count, number, shortDay } from "@/lib/format";
import { useFill } from "@/lib/fit";
import { hasModifier, isUndo, nameOf, useFilter, useKeys, useMedia, useReloadAfterJobs, useSize, useTrip, useTripId, useTurn } from "@/lib/hooks";
import { changedSince, CHOICES, choosing, countChoices, dayOf, decision, groupsOf, opinions, undoing, untouched, type Step as Made } from "@/lib/media";
import { pictureOf } from "@/lib/picture";
import { Preloader, type Want } from "@/lib/preload";
import { collectSettled, type Settled } from "@/lib/sets";
import { KEYS } from "@/lib/swipe";
import { useLiveView } from "@/lib/view";
import { canFill, WHOLE } from "@/lib/zoom";
import styles from "./sort.module.css";

const AHEAD = 6;
const THUMBS_AHEAD = 12;
/** Between a whole photo and the controls. */
const GAP = 8;
const NOTHING: Item[] = [];
const NONE: number[] = [];

type Turned = { id: number; guessed: boolean; turns: number };
type Step = Made | Settled;
type Card = { item: Item; role: "current" | "next" | "leaving"; toward?: Choice };

export default function SortPage() {
  const id = useTripId();
  const base = `/trips/${id}`;
  const { me, owner, notify } = useSession();
  const { trip, busy } = useTrip(id);
  const [hold, setHold] = useState<number[]>([]);
  const { items, byId, groups, split, others, error, reload, changeAll } = useMedia(id, hold);
  useReloadAfterJobs(trip, reload);

  const { filter, change, query, write } = useFilter(`${base}/sort`, TO_SORT);
  const key = filterQuery(filter, TO_SORT);
  const { turn, turnNeighbors, held: turnedHere } = useTurn(id, filter.unsure ? key : null);
  const viewer = useMemo(() => ({ me: me.id, similar: similarGroups(items ?? NOTHING), held: turnedHere }), [me.id, items, turnedHere]);
  const readable = useMemo(() => (items ?? NOTHING).filter((m) => !m.error), [items]);
  const matching = useMemo(() => applyFilter(readable, filter, viewer), [readable, filter, viewer]);

  const [deck, setDeck] = useState<decks.Deck>();
  const [keep, setKeep] = useState<Item>();
  if (items && deck?.filter !== key && (!split || others)) {
    // The address holds the photo someone left from, to compare it with similar ones.
    const left = byId.get(Number(new URLSearchParams(query).get("at")));
    setDeck(decks.newDeck(key, matching, me.id, deck ? keep : left, split ? others : undefined));
  }
  const cards = useMemo(() => (deck ? decks.deal(matching, deck, me.id, filter.order, byId, split ? others : undefined) : NOTHING), [matching, deck, me.id, filter.order, byId, split, others]);
  const current = cards[0] as Item | undefined;
  if (deck && current && !deck.back && deck.from?.id !== current.id) setDeck({ ...deck, from: current });
  const held = split && deck ? decks.holding(cards, deck, me.id, byId, AHEAD) : NONE;
  if (held.join() !== hold.join()) setHold(held);

  // The decision a photo had when it came on screen. A choice may only replace that one.
  const [front, setFront] = useState<{ id: number; tag?: string }>();
  if (current && front?.id !== current.id) setFront({ id: current.id, tag: current.decided?.tag });
  const overtaken = current?.decided && front?.id === current.id && current.decided.by !== me.id && current.decided.tag !== front.tag ? current.decided : undefined;

  const [history, setHistory] = useState<Step[]>([]);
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
  const [screen, top, bottom] = [useRef<HTMLDivElement>(null), useRef<HTMLElement>(null), useRef<HTMLElement>(null)];
  const [stage, above, below] = [useSize(screen), useSize(top), useSize(bottom)];
  // On a phone on its side the controls sit beside the photo. Upright, only the round buttons are over a whole photo's corners.
  const beside = above.w > 0 && above.w < stage.w * 0.6;
  const insets = beside ? { top: 0, right: above.w + 2 * GAP, bottom: 0, left: 0 } : { top: above.h && above.h + GAP, right: 0, bottom: below.h && below.h + GAP, left: 0 };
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
    if (item?.decided && !untouched(item, last)) return notify(tellStood([{ id: item.id, change, decided: item.decided }]));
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

  const counts = useMemo(() => countChoices(readable, me.id), [readable, me.id]);
  const stack: Card[] = [
    ...cards.slice(0, 2).map((item, i): Card => ({ item, role: i ? "next" : "current", toward: !i && deck?.back?.id === item.id ? deck.back.choice : undefined })),
    ...leaving.filter((l) => l.item.id !== current?.id && l.item.id !== cards[1]?.id).map(({ item, choice }): Card => ({ item, role: "leaving", toward: choice })),
  ].sort((a, b) => a.item.id - b.item.id);

  const similar = current && current.group !== null ? readable.filter((m) => m.group === current.group).length : 0;
  const offerFix = turned && turned.id === current?.id && turned.guessed && turned.turns % 4 !== 0;
  const placeOf = (at: number) => `${shortDay(dayOf(readable[at]), true)}, ${number(at + 1)} of ${number(readable.length)}`;
  const summary = key.replace(/&?order=\w+/, "") ? describeFilter(filter, trip?.sources, trip?.who, trip?.parts) || "Everything" : "";
  const part = current && trip?.parts.find((p) => p.id === current.part)?.name;

  return (
    <main className={styles.screen} data-panel={filtering || undefined} style={{ "--clear-top": `${insets.top}px`, "--clear-right": `${insets.right}px`, "--clear-bottom": `${insets.bottom}px` } as CSSProperties}>
      <h1 className="visually-hidden">Sort {trip?.name}</h1>
      <header ref={top} className={styles.top}>
        <IconLink className="glass" href={base} aria-label="Back to trip">
          <BackIcon />
        </IconLink>
        <div className={`glass ${styles.progress}`}>
          <div className={styles.said}>
            {summary ? (
              <>
                <p className={styles.summary}>{summary}</p>
                <p>{number(cards.length)} left</p>
              </>
            ) : (
              items && (
                <p>
                  {part && `${part}, `}
                  {number(counts.total - counts.todo)} of {number(counts.total)} sorted
                </p>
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
        <IconButton className="glass" aria-label="Undo" aria-keyshortcuts="z" disabled={!history.length} onClick={pressed(undo)}>
          <UndoIcon />
        </IconButton>
      </header>

      <div ref={screen} className={styles.stage}>
        {current && !fills(current) && <Backdrop item={current} />}
        {stack.map(({ item, role, toward }) => (
          <SwipeCard key={item.id} item={item} role={role} toward={toward} view={view} stage={stage} insets={insets} fill={fills(item)} sound={sound} onSound={setSound} onChoose={choose} onHint={setHint} onZoom={zoomOrLearn} />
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
        {items && deck && !current && (
          <End
            base={base}
            summary={summary}
            passed={deck.passed.size}
            total={counts.total}
            todo={counts.todo}
            busy={busy}
            owner={owner}
            maybe={split ? (owner ? readable.filter((m) => m.stuck).length : 0) : counts.maybe}
            elsewhere={split && !summary ? readable.filter((m) => !m.decided && !(owner && m.stuck)).length : 0}
            changed={owner && trip ? changedSince(readable, trip.sources, me.id).length : 0}
            finished={trip?.finished ?? false}
            groups={groupsOf(readable, groups!, me.id, owner).filter((g) => !g.resolved).length}
            onClear={clear}
            onAgain={() => setDeck({ filter: key, passed: new Set() })}
          />
        )}
      </div>

      <div className={styles.under}>
        <div className={styles.tools}>
          {current?.kind === "photo" && !lesson.open && <TurnButtons onTurn={(turns) => void rotate(turns)} over="together" />}
          <span />
          {current && canFill(current, stage) && (
            <IconButton className="glass" aria-label={fill ? "Show the whole photo" : "Fill the screen"} onClick={pressed(toggleFill)}>
              {fill ? <FitIcon /> : <FillIcon />}
            </IconButton>
          )}
          {current?.kind === "video" && (
            <IconButton
              className="glass"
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
          <IconButton
            className="glass"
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
        </div>
        <div className={styles.info}>
          {offerFix && (
            <Button kind="text" className="glass" onClick={() => void fixNext(turned)}>
              {filter.order === "newest" ? "Also fix the ones before it" : "Also fix the next photos"}
            </Button>
          )}
          {!offerFix && current?.unsure && (
            <Button kind="text" className="glass" onClick={pressed(() => void turn([current.id], 0))}>
              Confirm rotation
            </Button>
          )}
          {!offerFix && current?.soft && <span className="glass">May be blurry</span>}
          {!offerFix && current && similar > 1 && (
            <Link className="glass" href={`${base}/duplicates?group=${current.group}&from=sort`} prefetch={false} onClick={() => write([key, `at=${current.id}`].filter(Boolean).join("&"))}>
              {similar} similar
            </Link>
          )}
          {!offerFix && owner && current?.live && (
            <Button kind="text" className="glass" onClick={pressed(() => setFraming(current.id))}>
              Choose frame
            </Button>
          )}
          {!offerFix &&
            current &&
            !overtaken &&
            opinions(current, me.id).map(([person, choice]) => (
              <span key={person} className="glass">
                {nameOf(person)}: {CHOICES[choice].label}
              </span>
            ))}
        </div>
        <footer ref={bottom} className={styles.bottom}>
          <ChoiceBar value={current ? decision(current, me.id) : null} onChoose={choose} disabled={!current} keys="arrows" />
        </footer>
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
  summary: string;
  passed: number;
  total: number;
  todo: number;
  busy: boolean;
  owner: boolean;
  maybe: number;
  /** Photos of a split deck that wait for someone else. */
  elsewhere: number;
  groups: number;
  finished: boolean;
  changed: number;
  onClear: () => void;
  onAgain: () => void;
};

function End({ base, summary, passed, total, todo, busy, owner, maybe, elsewhere, groups, finished, changed, onClear, onAgain }: EndProps) {
  if (!total)
    return (
      <Empty title={busy ? "Getting your photos ready" : "No photos yet"}>
        <p className="muted">{busy ? "The first ones show up here in a moment." : "Photos show up here once they're added to the trip."}</p>
        {owner && !busy && (
          <ButtonLink kind="primary" href={`${base}/add`}>
            Add photos
          </ButtonLink>
        )}
      </Empty>
    );
  if (summary && !passed)
    return (
      <Empty title="Nothing matches these filters">
        <p className="muted">{summary}</p>
        <Button kind="primary" onClick={onClear}>
          Clear filters
        </Button>
      </Empty>
    );
  if (summary)
    return (
      <Empty title="That's everything with these filters">
        <p className="muted">{summary}</p>
        <Button kind="primary" onClick={onClear}>
          {todo ? `Go to the ${number(todo)} left to sort` : "Clear filters"}
        </Button>
        <Button onClick={onAgain}>Go through them again</Button>
      </Empty>
    );
  const steps = [
    groups > 0 && { href: "duplicates", label: `Choose between similar shots (${number(groups)})` },
    maybe > 0 && { href: "compare", label: `Compare the ones you weren't sure about (${number(maybe)})` },
    owner && !finished && { href: "finish", label: "Finish the trip" },
    changed > 0 && { href: "finish", label: `Update the folders (${number(changed)} changed)` },
    { href: "grid", label: "See everything in the grid" },
  ].filter((s) => !!s);
  return (
    <Empty title={elsewhere ? "Nothing left for you right now" : "All sorted"}>
      <p className="muted">{elsewhere ? `${count(elsewhere, "photo is", "photos are")} with someone else. Any they let go of show up here.` : busy ? "More photos are still being added." : "Here's what you can do next."}</p>
      {steps.map((step, i) => (
        <ButtonLink key={step.href} kind={i ? "plain" : "primary"} href={`${base}/${step.href}`}>
          {step.label}
        </ButtonLink>
      ))}
    </Empty>
  );
}
