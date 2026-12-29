"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, type Found, type Item, type SearchStatus, type Trip, type WhoAnswer } from "@/lib/api";
import type { Filter } from "@/lib/filter";
import { count, number } from "@/lib/format";
import { useAction, useLoadWhenVisible } from "@/lib/hooks";
import { daysIn, fold, suggest, tidy, understand, type Names, type Suggestion } from "@/lib/search";
import { useSession } from "./App";
import { Dialog } from "./Dialog";
import { BackIcon, CloseIcon, SearchIcon } from "./Icons";
import { Button, IconButton } from "./ui";
import styles from "./Search.module.css";

type Props = { trip: Trip; items: Item[]; filter: Filter; change: (changes: (now: Filter) => Partial<Filter>) => void; /** The names in the filters follow a new one. */ reload: () => Promise<unknown>; onClose: () => void };

const none: Pick<Filter, "who" | "part" | "set" | "find" | "more"> = { who: [], part: [], set: [], find: "", more: 0 };

/** One field for everything: people, parts, collections and days by name, files, and what photos show in any words. */
export function Search({ trip, items, filter, change, reload, onClose }: Props) {
  const { owner } = useSession();
  const names: Names = useMemo(() => ({ people: trip.who, parts: trip.parts, collections: trip.collections, days: daysIn(items) }), [trip, items]);
  // The search that's on, as someone would type it, so it can be changed instead of typed again.
  const [text, setText] = useState(() => {
    const called = (ids: number[], all: Names["people"]) => ids.flatMap((id) => all.find((n) => n.id === id)?.name ?? []);
    return [...called(filter.who, trip.who), ...called(filter.part, trip.parts), ...called(filter.set, trip.collections), filter.find].filter(Boolean).join(" ");
  });
  const [naming, setNaming] = useState(false);
  const typed = tidy(text);
  const { words } = useMemo(() => understand(text, names), [text, names]);
  const offers = useMemo(() => suggest(text, names), [text, names]);

  /** A new search takes the place of the one before. The other filters stay. */
  function look(text: string, also?: Suggestion) {
    const { words, day, type, ...found } = understand(text, names);
    if (also) (found[also.facet as "who"] ??= []).push(also.value as number);
    const days = also?.facet === "day" ? [also.value as string] : day;
    go({ ...found, ...(days.length && { day: days }), ...(type.length && { type }), find: words });
  }
  function go(to: Partial<Filter>) {
    change(() => ({ ...none, ...to, order: to.find ? "best" : "oldest" }));
    onClose();
  }

  if (naming) return <Namer trip={trip.id} name={words} onBack={() => setNaming(false)} onClose={onClose} onNamed={async (who) => (await reload(), go({ who: [who] }))} />;
  return (
    <Dialog title="Search" top onClose={onClose}>
      <form
        className={styles.field}
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          look(text);
        }}
      >
        <SearchIcon />
        <input data-autofocus type="search" enterKeyHint="search" value={text} onChange={(e) => setText(e.target.value)} onFocus={(e) => e.target.select()} aria-label="Search the photos" placeholder={owner ? "Tiles, a name, 3 May" : "A name, 3 May, a file"} maxLength={120} autoComplete="off" autoCapitalize="off" spellCheck={false} />
        <IconButton type="button" onClick={onClose} aria-label="Close search">
          <CloseIcon />
        </IconButton>
      </form>
      <ul className={styles.offers} aria-label="Suggestions">
        {typed && words && (
          <Offer name={`“${words}”`} kind={owner ? (words === typed ? "What photos show, or a file" : `With ${typed.split(" ").filter((w) => !words.split(" ").includes(w)).join(" ")}`) : "Name of a file"} onPick={() => look(text)} />
        )}
        {typed && words !== typed && <Offer name={`“${typed}”`} kind="Only as words" onPick={() => go({ find: typed })} />}
        {offers.map((o) => (
          <Offer key={`${o.facet}-${o.value}`} name={o.rest ? `${o.name}, ${o.rest}` : o.name} kind={o.kind} onPick={() => look(o.rest, o)} />
        ))}
        {owner && words && words === typed && !offers.length && words.split(" ").length < 4 && <Offer name={`Someone called ${words}`} kind="Say who it is" onPick={() => setNaming(true)} />}
      </ul>
      {owner && <Status trip={trip.id} />}
    </Dialog>
  );
}

const Offer = ({ name, kind, onPick }: { name: string; kind: ReactNode; onPick: () => void }) => (
  <li>
    <button onClick={onPick}>
      <strong>{name}</strong>
      <span>{kind}</span>
    </button>
  </li>
);

/** Turns on looking at what's in the photos, and says how far that is. */
function Status({ trip }: { trip: number }) {
  const [status, setStatus] = useState<SearchStatus>();
  const { busy, run } = useAction();
  const load = useCallback(() => void api<SearchStatus>(`trips/${trip}/search`).then(setStatus, () => {}), [trip]);
  useLoadWhenVisible(load);
  const job = status?.job;
  const working = job?.state === "queued" || job?.state === "running";
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(() => !document.hidden && load(), 1500);
    return () => clearInterval(timer);
  }, [working, load]);
  const turn = (action: "on" | "off") => void run(async () => setStatus(await api<SearchStatus>(`trips/${trip}/search`, { action })));
  if (!status) return null;
  if (!status.on)
    return (
      <div className={styles.status}>
        <p>Search by what photos show, like “tiles”, “blue door” or “perro en la playa”.</p>
        <p className="muted small">It all happens on this Mac. The first time, it downloads {number(status.size)} MB from Hugging Face. Your photos and what you search for aren&apos;t sent anywhere. Names, days and files work without it.</p>
        <Button kind="primary" disabled={busy} onClick={() => turn("on")}>
          Turn on
        </Button>
      </div>
    );
  if (job?.state === "failed")
    return (
      <div className={styles.status} role="alert">
        <p>{job.error}</p>
        <Button disabled={busy} onClick={() => turn("on")}>
          Try again
        </Button>
      </div>
    );
  if (working)
    return (
      <div className={styles.status}>
        <p className={styles.progress}>
          <span>{job.message ? "Downloading what search needs" : "Looking at what's in the photos"}</span>
          <span className="muted">{job.state === "queued" ? "Waiting for other tasks" : `${number(job.done)} of ${number(job.total)}${job.message ? " MB" : ""}`}</span>
        </p>
        <progress aria-label="Getting search ready" max={job.total || 1} value={job.done} />
        <p className="muted small">You can search and sort meanwhile. It finds more as it goes.</p>
      </div>
    );
  return (
    <div className={`${styles.status} ${styles.quiet}`}>
      <p className="muted small">{status.left ? `${count(status.left, "photo")} still to look at.` : "Works in English, Spanish and other languages."}</p>
      <Button kind="text" className="small" disabled={busy} onClick={() => turn("off")} aria-label="Turn off searching by what photos show">
        Turn off
      </Button>
    </div>
  );
}

/** Says which of the people that were found has this name. The Who page does the rest. */
function Namer({ trip, name, onNamed, onBack, onClose }: { trip: number; name: string; onNamed: (who: number) => Promise<unknown>; onBack: () => void; onClose: () => void }) {
  const [answer, setAnswer] = useState<WhoAnswer>();
  const [called, setCalled] = useState(() => name.charAt(0).toUpperCase() + name.slice(1));
  const { busy, run } = useAction();
  useEffect(() => void api<WhoAnswer>(`trips/${trip}/who`).then(setAnswer, () => setAnswer({ on: false, people: [], left: 0, job: null })), [trip]);
  const loose = answer?.people.filter((p) => !p.name) ?? [];
  const pick = (who: Found) =>
    void run(async () => {
      const { people } = await api<WhoAnswer>(`trips/${trip}/who`, { action: "name", who: who.id, name: called.trim() });
      // A name that someone already has joins the two, and then only that one is left.
      await onNamed(people.find((p) => fold(p.name) === fold(called.trim()))?.id ?? who.id);
    });
  return (
    <Dialog title={`Who is ${called}?`} top onClose={onClose}>
      <div className={styles.field}>
        <IconButton onClick={onBack} aria-label="Back to search">
          <BackIcon />
        </IconButton>
        <input value={called} onChange={(e) => setCalled(e.target.value)} aria-label="Name" maxLength={60} autoComplete="off" />
      </div>
      {loose.length > 0 && (
        <>
          <p className={styles.ask}>Tap {called.trim() || "someone"}.</p>
          <ul className={styles.faces} aria-label="People without a name">
            {loose.map((p) => (
              <li key={p.id}>
                <button disabled={busy || !called.trim()} onClick={() => pick(p)} aria-label={`${called}, in ${count(p.media, "photo")}`}>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={`/api/faces/${p.faces[0]}`} alt="" loading="lazy" draggable={false} />
                  <span>{number(p.media)}</span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      {answer && (
        <p className={`muted small ${styles.ask}`}>
          {loose.length ? "The number is how many photos they're in. " : answer.on ? "Everyone who was found has a name already. " : "Finding people is off. "}
          <Link href={`/trips/${trip}/who`}>{answer.on ? "See everyone who was found" : "Find people in photos"}</Link>
        </p>
      )}
    </Dialog>
  );
}
