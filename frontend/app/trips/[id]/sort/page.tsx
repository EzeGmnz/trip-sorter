"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { SaveStatus, useSession } from "@/components/App";
import { ChoiceBar, release } from "@/components/ChoiceBar";
import { Dialog } from "@/components/Dialog";
import { BackIcon, ChoiceIcon, FilterIcon, RotateIcon, SoundIcon } from "@/components/Icons";
import { EXIT_TIME, SwipeCard } from "@/components/SwipeCard";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { api, fileUrl, type Choice, type Item } from "@/lib/api";
import { count, number } from "@/lib/format";
import { hasModifier, isUndo, useKeys, useMedia, useReloadAfterJobs, useTrip, useTripId } from "@/lib/hooks";
import { CHOICES, countChoices, FILTERS, groupsOf, matches, otherVotes, ownVote, type Filter } from "@/lib/media";
import { KEYS } from "@/lib/swipe";
import styles from "./sort.module.css";

const AHEAD = 6;

type Deck = { filter: Filter; ids: number[]; at: number };
type Turned = { id: number; unsure: boolean; turns: number };

export default function SortPage() {
  const id = useTripId();
  const base = `/trips/${id}`;
  const { me, owner, notify } = useSession();
  const { trip, busy } = useTrip(id);
  const { items, byId, groups, error, reload, vote } = useMedia(id);
  useReloadAfterJobs(trip, reload);

  // "To sort" always follows the live list. Other filters keep their photos in place while choices change.
  const [deck, setDeck] = useState<Deck>({ filter: "todo", ids: [], at: 0 });
  const [history, setHistory] = useState<{ id: number; previous: Choice | null; choice: Choice }[]>([]);
  const [leaving, setLeaving] = useState<{ item: Item; choice: Choice }[]>([]);
  const [returning, setReturning] = useState<{ id: number; choice: Choice }>();
  const [hint, setHint] = useState<Choice | null>(null);
  const [zoomedId, setZoomedId] = useState<number>();
  const [sound, setSound] = useState(false);
  const [filtering, setFiltering] = useState(false);
  const [turned, setTurned] = useState<Turned>();
  const [turning, setTurning] = useState("");

  const todo = deck.filter === "todo";
  let cards: Item[] = [];
  if (items && todo) {
    cards = items.filter((m) => matches(m, "todo", me.id));
    const back = returning && cards.find((m) => m.id === returning.id);
    if (back) cards = [back, ...cards.filter((m) => m !== back)];
  } else if (items) {
    cards = deck.ids.slice(deck.at).flatMap((mediaId) => byId.get(mediaId) ?? []);
  }
  const current = cards[0] as Item | undefined;
  const zoomed = current !== undefined && zoomedId === current.id;

  const ahead = cards.slice(1, 1 + AHEAD).map((m) => fileUrl(m, m.kind === "video" ? "frame2" : "view"));
  const aheadKey = ahead.join("|");
  const loaded = useRef(new Map<string, HTMLImageElement>());
  useEffect(() => {
    const wanted = aheadKey ? aheadKey.split("|") : [];
    for (const src of loaded.current.keys()) if (!wanted.includes(src)) loaded.current.delete(src);
    for (const src of wanted) {
      if (loaded.current.has(src)) continue;
      const image = new Image();
      image.onerror = () => loaded.current.delete(src);
      image.src = src;
      loaded.current.set(src, image);
    }
  }, [aheadKey]);

  function choose(choice: Choice) {
    if (!current) return;
    const item = current;
    setHistory((all) => [...all, { id: item.id, previous: ownVote(item, me.id), choice }]);
    setLeaving((all) => [...all.filter((l) => l.item.id !== item.id), { item, choice }]);
    setTimeout(() => setLeaving((all) => all.filter((l) => l.item.id !== item.id)), EXIT_TIME);
    setReturning(undefined);
    setTurned(undefined);
    setHint(null);
    if (!todo) setDeck({ ...deck, at: deck.at + 1 });
    vote(item.id, choice);
  }

  function undo() {
    const last = history.at(-1);
    if (!last) return;
    setHistory(history.slice(0, -1));
    setLeaving((all) => all.filter((l) => l.item.id !== last.id));
    setReturning({ id: last.id, choice: last.choice });
    setTurned(undefined);
    if (!todo) setDeck({ ...deck, at: Math.max(0, deck.ids.indexOf(last.id)) });
    vote(last.id, last.previous);
  }

  function show(filter: Filter) {
    const ids = (items ?? []).filter((m) => matches(m, filter, me.id)).map((m) => m.id);
    const fresh = ids.findIndex((mediaId) => ownVote(byId.get(mediaId)!, me.id) === null);
    setDeck({ filter, ids, at: Math.max(0, fresh) });
    setHistory([]);
    setReturning(undefined);
    setFiltering(false);
  }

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
      notify(changed ? `Turned ${count(changed, "more photo")}.` : "No other photos needed turning.");
    } catch (e) {
      notify(e);
    } finally {
      setTurned(undefined);
      await reload();
      setTurning("");
    }
  }

  function toggleZoom() {
    if (current?.kind === "photo") setZoomedId(zoomed ? undefined : current.id);
    else {
      const player = document.querySelector<HTMLVideoElement>("[data-testid=card] video");
      if (player?.paused) player.play().catch(() => {});
      else player?.pause();
    }
  }

  useKeys((e) => {
    if (isUndo(e)) {
      e.preventDefault();
      undo();
      return;
    }
    if (hasModifier(e)) return;
    const choice = KEYS[e.key];
    if (choice) {
      e.preventDefault();
      if (!e.repeat) choose(choice);
    } else if (e.key === " ") {
      e.preventDefault();
      if (!e.repeat) toggleZoom();
    } else if (e.key === "Escape") setZoomedId(undefined);
    else if (e.key.toLowerCase() === "r" && !e.repeat) void rotate(e.shiftKey);
  });

  const mute = useCallback(() => setSound(false), []);

  const counts = items && countChoices(items, me.id);
  const stack: { item: Item; role: "current" | "next" | "leaving"; toward?: Choice }[] = [
    ...cards.slice(0, 2).map((item, i) => ({ item, role: i ? ("next" as const) : ("current" as const), toward: !i && returning?.id === item.id ? returning.choice : undefined })),
    ...leaving.filter((l) => l.item.id !== current?.id && l.item.id !== cards[1]?.id).map(({ item, choice }) => ({ item, role: "leaving" as const, toward: choice })),
  ].sort((a, b) => a.item.id - b.item.id);

  const similar = current?.group != null ? items?.filter((m) => m.group === current.group && !m.error).length ?? 0 : 0;
  const offerFix = turned && turned.id === current?.id && turned.unsure && turned.turns % 2 === 1;

  return (
    <main className={styles.screen}>
      <h1 className="visually-hidden">Sort {trip?.name}</h1>
      <header className={styles.top}>
        <Link className="icon" href={base} aria-label="Back to trip">
          <BackIcon />
        </Link>
        <p className={styles.progress}>
          {counts && (todo ? `${number(counts.total - counts.todo)} of ${number(counts.total)} sorted` : `${FILTERS[deck.filter]}, ${number(Math.min(deck.at + 1, deck.ids.length))} of ${number(deck.ids.length)}`)}
          <SaveStatus />
        </p>
        <button
          className="icon"
          aria-label={`Filter, now showing ${FILTERS[deck.filter]}`}
          onClick={(e) => {
            release(e);
            setFiltering(true);
          }}
        >
          <FilterIcon />
        </button>
      </header>

      <div className={styles.stage}>
        {stack.map(({ item, role, toward }) => (
          <SwipeCard
            key={item.id}
            item={item}
            role={role}
            toward={toward}
            zoomed={role === "current" && zoomed}
            sound={sound}
            onSoundBlocked={mute}
            onChoose={choose}
            onHint={setHint}
            onTap={toggleZoom}
          />
        ))}
        {hint && (
          <p className={`${styles.hint} ${styles[hint]}`} data-testid="hint">
            <ChoiceIcon choice={hint} />
            {CHOICES[hint].label}
          </p>
        )}
        {!items && (error ? <ErrorNote error={error} retry={reload} /> : <Loading label="Loading photos" />)}
        {items && !current && counts && (
          <End
            base={base}
            filter={deck.filter}
            total={counts.total}
            busy={busy}
            owner={owner}
            maybe={counts.maybe}
            groups={groupsOf(items, groups!, me.id, owner).filter((g) => !g.resolved).length}
            onShowTodo={() => show("todo")}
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
          <Link href={`${base}/duplicates?group=${current.group}`} prefetch={false}>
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
        <Dialog title="Show" onClose={() => setFiltering(false)}>
          <ul className={styles.filters}>
            {(Object.keys(FILTERS) as Filter[])
              .filter((f) => f !== "disagree" || owner)
              .map((f) => (
                <li key={f}>
                  <button aria-pressed={deck.filter === f} onClick={() => show(f)} data-autofocus={deck.filter === f || undefined}>
                    <span>{FILTERS[f]}</span>
                    <span className="muted">{number(items.filter((m) => matches(m, f, me.id)).length)}</span>
                  </button>
                </li>
              ))}
          </ul>
        </Dialog>
      )}
    </main>
  );
}

type EndProps = { base: string; filter: Filter; total: number; busy: boolean; owner: boolean; maybe: number; groups: number; onShowTodo: () => void };

function End({ base, filter, total, busy, owner, maybe, groups, onShowTodo }: EndProps) {
  if (!total)
    return (
      <Empty title={busy ? "Getting your photos ready" : "No photos yet"}>
        <p className="muted">{busy ? "They show up here as soon as the previews are done." : "Photos show up here once they're added to the trip."}</p>
      </Empty>
    );
  if (filter !== "todo")
    return (
      <Empty title={`That's everything in ${FILTERS[filter]}`}>
        <button className="button" onClick={onShowTodo}>
          Go to what&apos;s left to sort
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
