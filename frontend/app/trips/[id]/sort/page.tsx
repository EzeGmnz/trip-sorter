"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { SaveStatus, useSession } from "@/components/App";
import { ChoiceBar, release } from "@/components/ChoiceBar";
import { ContactStrip } from "@/components/ContactStrip";
import { FilterPanel } from "@/components/FilterPanel";
import { BackIcon, ChoiceIcon, CloseIcon, FilterIcon, RotateIcon, SoundIcon } from "@/components/Icons";
import { Lesson, useLesson } from "@/components/Lesson";
import { nextZoom, poster } from "@/components/Photo";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { EXIT_TIME, SwipeCard, togglePlay } from "@/components/SwipeCard";
import { api, type Choice, type Item } from "@/lib/api";
import * as decks from "@/lib/deck";
import { applyFilter, describeFilter, filterQuery, similarGroups, TO_SORT, type Filter } from "@/lib/filter";
import { count, number, shortDay } from "@/lib/format";
import { hasModifier, isUndo, useFilter, useKeys, useMedia, useReloadAfterJobs, useTrip, useTripId } from "@/lib/hooks";
import { CHOICES, countChoices, dayOf, groupsOf, otherVotes, ownVote } from "@/lib/media";
import { KEYS } from "@/lib/swipe";
import { WHOLE, type View } from "@/lib/zoom";
import styles from "./sort.module.css";

const AHEAD = 6;
const NOTHING: Item[] = [];

type Turned = { id: number; unsure: boolean; turns: number };
type Card = { item: Item; role: "current" | "next" | "leaving"; toward?: Choice };

export default function SortPage() {
  const id = useTripId();
  const base = `/trips/${id}`;
  const { me, owner, notify } = useSession();
  const { trip, busy } = useTrip(id);
  const { items, byId, groups, error, reload, vote } = useMedia(id);
  useReloadAfterJobs(trip, reload);

  const { filter, change, query, write } = useFilter(`${base}/sort`, TO_SORT, owner);
  const key = filterQuery(filter, TO_SORT);
  const viewer = useMemo(() => ({ me: me.id, similar: similarGroups(items ?? NOTHING) }), [me.id, items]);
  const readable = useMemo(() => (items ?? NOTHING).filter((m) => !m.error), [items]);
  const matching = useMemo(() => applyFilter(readable, filter, viewer), [readable, filter, viewer]);

  const [deck, setDeck] = useState<decks.Deck>();
  const [keep, setKeep] = useState<Item>();
  if (items && deck?.filter !== key) {
    // The address holds the photo someone left from, to compare it with similar ones.
    const left = byId.get(Number(new URLSearchParams(query).get("at")));
    setDeck(decks.newDeck(key, matching, me.id, deck ? keep : left));
  }
  const cards = useMemo(() => (deck ? decks.deal(matching, deck, me.id, filter.newest, byId) : NOTHING), [matching, deck, me.id, filter.newest, byId]);
  const current = cards[0] as Item | undefined;

  const [history, setHistory] = useState<{ id: number; previous: Choice | null; choice: Choice }[]>([]);
  const [leaving, setLeaving] = useState<{ item: Item; choice: Choice }[]>([]);
  const [hint, setHint] = useState<Choice | null>(null);
  const [zoom, setZoom] = useState<{ id?: number; view: View }>({ view: WHOLE });
  const [sound, setSound] = useState(false);
  const [filtering, setFiltering] = useState(false);
  const [turned, setTurned] = useState<Turned>();
  const [turning, setTurning] = useState("");
  const lesson = useLesson();
  const view = zoom.id === current?.id ? zoom.view : WHOLE;

  const aheadKey = cards
    .slice(1, 1 + AHEAD)
    .map(poster)
    .join("|");
  const loaded = useRef(new Map<string, HTMLImageElement>());
  useEffect(() => {
    const wanted = aheadKey ? aheadKey.split("|") : [];
    for (const src of loaded.current.keys()) if (!wanted.includes(src)) loaded.current.delete(src);
    wanted.forEach((src, i) => {
      let image = loaded.current.get(src);
      if (!image) {
        image = new Image();
        image.onerror = () => loaded.current.delete(src);
        image.src = src;
        loaded.current.set(src, image);
      }
      // Ready to paint before its card is on top.
      if (i < 2) image.decode().catch(() => {});
    });
  }, [aheadKey]);

  function choose(choice: Choice) {
    if (!current || !deck) return;
    const item = current;
    setHistory((all) => [...all, { id: item.id, previous: ownVote(item, me.id), choice }]);
    setLeaving((all) => [...all.filter((l) => l.item.id !== item.id), { item, choice }]);
    setTimeout(() => setLeaving((all) => all.filter((l) => l.item.id !== item.id)), EXIT_TIME);
    setTurned(undefined);
    setHint(null);
    setZoom({ view: WHOLE });
    setDeck(decks.choose(deck, item.id));
    lesson.finish();
    vote(item.id, choice);
  }

  function undo() {
    const last = history.at(-1);
    if (!last || !deck) return;
    setHistory(history.slice(0, -1));
    setLeaving((all) => all.filter((l) => l.item.id !== last.id));
    setTurned(undefined);
    setZoom({ view: WHOLE });
    setDeck(decks.takeBack(deck, last.id, last.choice));
    vote(last.id, last.previous);
  }

  const narrow = (changes: (now: Filter) => Partial<Filter>) => {
    setKeep(current);
    change(changes);
  };
  const clear = () => narrow((now) => ({ ...TO_SORT, newest: now.newest }));

  async function rotate(left: boolean) {
    if (!current || current.kind !== "photo" || turning) return;
    const { id: mediaId, unsure } = current;
    setTurning("Turning");
    try {
      await api(`media/${mediaId}/rotate`, left ? { left } : {});
      setTurned((t) => (t?.id === mediaId ? { ...t, turns: t.turns + (left ? 3 : 1) } : { id: mediaId, unsure, turns: left ? 3 : 1 }));
      await reload();
    } catch (e) {
      notify(e);
    } finally {
      setTurning("");
    }
  }

  async function fixNext({ id: mediaId, turns }: Turned) {
    setTurning("Fixing the next photos");
    try {
      const { changed } = await api<{ changed: number }>(`media/${mediaId}/rotate`, { following: turns % 4 });
      notify(changed ? `Turned ${count(changed, "more photo")}` : "No other photos needed turning");
    } catch (e) {
      notify(e);
    } finally {
      setTurned(undefined);
      await reload();
      setTurning("");
    }
  }

  const toggleZoom = () => {
    if (lesson.open) lesson.finish();
    else if (current) setZoom({ id: current.id, view: nextZoom(view) });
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
      if (current?.kind === "photo") toggleZoom();
      else togglePlay(document.querySelector<HTMLVideoElement>("[data-testid=card] video"));
    } else if (e.key === "Escape") {
      if (view !== WHOLE) setZoom({ view: WHOLE });
      else setFiltering(false);
    } else if (e.key.toLowerCase() === "r" && !e.repeat) void rotate(e.shiftKey);
    else if (e.key.toLowerCase() === "f") setFiltering(!filtering);
  });

  const counts = useMemo(() => countChoices(readable, me.id), [readable, me.id]);
  const stack: Card[] = [
    ...cards.slice(0, 2).map((item, i): Card => ({ item, role: i ? "next" : "current", toward: !i && deck?.back?.id === item.id ? deck.back.choice : undefined })),
    ...leaving.filter((l) => l.item.id !== current?.id && l.item.id !== cards[1]?.id).map(({ item, choice }): Card => ({ item, role: "leaving", toward: choice })),
  ].sort((a, b) => a.item.id - b.item.id);

  const similar = current && current.group !== null ? readable.filter((m) => m.group === current.group).length : 0;
  const offerFix = turned && turned.id === current?.id && turned.unsure && turned.turns % 4 !== 0;
  const summary = key.replace(/&?order=newest/, "") ? describeFilter(filter, trip?.sources) || "Everything" : "";

  return (
    <main className={styles.screen} data-panel={filtering || undefined}>
      <h1 className="visually-hidden">Sort {trip?.name}</h1>
      <header className={styles.top}>
        <Link className="icon" href={base} aria-label="Back to trip">
          <BackIcon />
        </Link>
        <div className={styles.progress}>
          {summary ? (
            <>
              <p className={styles.summary}>{summary}</p>
              <p>{number(cards.length)} left</p>
            </>
          ) : (
            items && (
              <p>
                {number(counts.total - counts.todo)} of {number(counts.total)} sorted
              </p>
            )
          )}
          <SaveStatus />
        </div>
        {summary && (
          <button className="icon" aria-label="Clear filters" onClick={clear}>
            <CloseIcon />
          </button>
        )}
        <button
          className="icon"
          aria-label="Filters"
          aria-expanded={filtering}
          aria-keyshortcuts="f"
          onClick={(e) => {
            release(e);
            setFiltering(!filtering);
          }}
        >
          <FilterIcon />
        </button>
      </header>

      {readable.length > 0 && (
        <ContactStrip
          className={styles.strip}
          items={readable}
          me={me.id}
          currentId={current?.id ?? -1}
          label={current ? `Photo ${number(readable.indexOf(current) + 1)} of ${number(readable.length)} in the trip, ${shortDay(dayOf(current))}` : `${number(readable.length)} in the trip`}
        />
      )}

      <div className={styles.stage}>
        {stack.map(({ item, role, toward }) => (
          <SwipeCard
            key={item.id}
            item={item}
            role={role}
            toward={toward}
            view={role === "current" ? view : WHOLE}
            onView={(next) => setZoom({ id: item.id, view: next })}
            sound={sound}
            onSound={setSound}
            onChoose={choose}
            onHint={setHint}
            onZoom={toggleZoom}
          />
        ))}
        {hint && (
          <p className={styles.hint} data-choice={hint} data-testid="hint">
            <ChoiceIcon choice={hint} />
            {CHOICES[hint].label}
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
            maybe={counts.maybe}
            groups={groupsOf(readable, groups!, me.id, owner).filter((g) => !g.resolved).length}
            onClear={clear}
            onAgain={() => setDeck({ filter: key, passed: new Set() })}
          />
        )}
      </div>

      <div className={styles.info}>
        {turning && <span role="status">{turning}</span>}
        {offerFix && !turning && (
          <button className="text-button" onClick={() => void fixNext(turned)}>
            Also fix the next photos
          </button>
        )}
        {!offerFix && current?.soft && <span>May be blurry</span>}
        {!offerFix && current && similar > 1 && (
          <Link
            href={`${base}/duplicates?group=${current.group}&from=sort`}
            prefetch={false}
            onClick={() => write([key, `at=${current.id}`].filter(Boolean).join("&"))}
          >
            {similar} similar
          </Link>
        )}
        {!offerFix &&
          current &&
          otherVotes(current, me.id).map(([person, choice]) => (
            <span key={person}>
              {trip?.people.find((p) => p.id === Number(person))?.name ?? "Someone"}: {CHOICES[choice].label}
            </span>
          ))}
        {current?.kind === "video" && (
          <button
            className="icon"
            aria-label={sound ? "Turn sound off" : "Turn sound on"}
            aria-pressed={sound}
            onClick={(e) => {
              release(e);
              setSound(!sound);
            }}
          >
            <SoundIcon on={sound} />
          </button>
        )}
        {current?.kind === "photo" && (
          <button
            className="icon"
            aria-label="Turn photo right"
            aria-keyshortcuts="r"
            disabled={!!turning}
            onClick={(e) => {
              release(e);
              void rotate(false);
            }}
          >
            <RotateIcon />
          </button>
        )}
      </div>

      <footer className={styles.bottom}>
        <ChoiceBar value={current ? ownVote(current, me.id) : null} onChoose={choose} onUndo={undo} canUndo={history.length > 0} disabled={!current} keys />
      </footer>

      {filtering && items && (
        <FilterPanel
          items={readable}
          filter={filter}
          viewer={viewer}
          owner={owner}
          sources={trip?.sources ?? []}
          found={cards.length}
          change={narrow}
          atRest={!summary}
          onClear={clear}
          onClose={() => setFiltering(false)}
        />
      )}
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
  groups: number;
  onClear: () => void;
  onAgain: () => void;
};

function End({ base, summary, passed, total, todo, busy, owner, maybe, groups, onClear, onAgain }: EndProps) {
  if (!total)
    return (
      <Empty title={busy ? "Getting your photos ready" : "No photos yet"}>
        <p className="muted">{busy ? "They show up here as soon as the previews are done." : "Photos show up here once they're added to the trip."}</p>
      </Empty>
    );
  if (summary && !passed)
    return (
      <Empty title="Nothing matches these filters">
        <p className="muted">{summary}</p>
        <button className="button primary" onClick={onClear}>
          Clear filters
        </button>
      </Empty>
    );
  if (summary)
    return (
      <Empty title="That's everything with these filters">
        <p className="muted">{summary}</p>
        <button className="button primary" onClick={onClear}>
          {todo ? `Go to the ${number(todo)} left to sort` : "Clear filters"}
        </button>
        <button className="button" onClick={onAgain}>
          Go through them again
        </button>
      </Empty>
    );
  const steps = [
    groups > 0 && { href: "duplicates", label: `Choose between similar shots (${number(groups)})` },
    maybe > 0 && { href: "compare", label: `Compare the ones you weren't sure about (${number(maybe)})` },
    owner && { href: "finish", label: "Finish the trip" },
    { href: "grid", label: "See everything in the grid" },
  ].filter((s) => !!s);
  return (
    <Empty title="All sorted">
      <p className="muted">{busy ? "More photos are still being added." : "Here's what you can do next."}</p>
      {steps.map((step, i) => (
        <Link key={step.href} className={i ? "button" : "button primary"} href={`${base}/${step.href}`}>
          {step.label}
        </Link>
      ))}
    </Empty>
  );
}
