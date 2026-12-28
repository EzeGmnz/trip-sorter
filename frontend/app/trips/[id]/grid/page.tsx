"use client";

import { memo, useCallback, useRef, useState, type PointerEvent } from "react";
import { useSession } from "@/components/App";
import { ChoiceBar } from "@/components/ChoiceBar";
import { Dialog } from "@/components/Dialog";
import { BackIcon, ChoiceIcon, CloseIcon, NextIcon } from "@/components/Icons";
import { Page } from "@/components/Page";
import { Picture, Shot } from "@/components/Photo";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { fileUrl, type Choice, type Item } from "@/lib/api";
import { clock, dayName, duration, number } from "@/lib/format";
import { hasModifier, useKeys, useMedia, useTrip, useTripId } from "@/lib/hooks";
import { byDay, CHOICE_ORDER, CHOICES, countChoices, otherVotes, ownVote } from "@/lib/media";
import styles from "./grid.module.css";

type Show = Choice | "todo" | "all";

const Tile = memo(function Tile({ item, choice, onOpen }: { item: Item; choice: Choice | null; onOpen: (id: number) => void }) {
  const label = `${item.kind === "video" ? "Video" : "Photo"} ${item.file}, ${item.error ? "couldn't be opened" : choice ? CHOICES[choice].label : "not sorted"}`;
  return (
    <li className={styles.tile} data-id={item.id}>
      <button onClick={() => onOpen(item.id)} aria-label={label} data-choice={choice ?? undefined}>
        {item.error ? <span className={styles.broken}>{item.file}</span> : <Picture src={fileUrl(item, "thumb")} alt="" lazy />}
        {choice && (
          <span className={`${styles.badge} ${styles[choice]}`}>
            <ChoiceIcon choice={choice} />
          </span>
        )}
        {item.kind === "video" && !item.error && <span className={styles.time}>{duration(item.seconds ?? 0)}</span>}
      </button>
    </li>
  );
});

export default function GridPage() {
  const id = useTripId();
  const { me } = useSession();
  const { trip } = useTrip(id);
  const { items, byId, error, reload, vote } = useMedia(id);
  const [show, setShow] = useState<Show>("all");
  // The photos to step through stay put while choices change.
  const [open, setOpen] = useState<{ ids: number[]; at: number }>();

  const visible = items?.filter((m) => show === "all" || (!m.error && (ownVote(m, me.id) ?? "todo") === show)) ?? [];
  // Reads the order from the page, so tiles don't have to draw again whenever the list changes.
  const list = useRef<HTMLDivElement>(null);
  const openItem = useCallback((itemId: number) => {
    const ids = [...(list.current?.querySelectorAll<HTMLElement>("[data-id]") ?? [])].map((tile) => Number(tile.dataset.id));
    setOpen({ ids, at: ids.indexOf(itemId) });
  }, []);

  const counts = items && countChoices(items, me.id);
  const tabs: { value: Show; label: string; count: number }[] = counts
    ? [
        { value: "all", label: "All", count: items.length },
        { value: "todo", label: "To sort", count: counts.todo },
        ...[...CHOICE_ORDER].reverse().map((c) => ({ value: c, label: CHOICES[c].label, count: counts[c] })),
      ]
    : [];
  const current = open && byId.get(open.ids[open.at]);

  return (
    <Page title="Grid" back={{ href: `/trips/${id}`, label: "trip" }} wide>
      {!items && (error ? <ErrorNote error={error} retry={reload} /> : <Loading label="Loading photos" />)}
      {items && (
        <div className={styles.tabs} role="group" aria-label="Show">
          {tabs.map((tab) => (
            <button key={tab.value} aria-pressed={show === tab.value} onClick={() => setShow(tab.value)}>
              {tab.label} <span className="muted">{number(tab.count)}</span>
            </button>
          ))}
        </div>
      )}
      {items && !visible.length && <Empty title={items.length ? "Nothing here" : "No photos yet"} />}
      <div ref={list}>
        {byDay(visible).map(({ day, items: shots }, i) => (
          <section key={`${day}-${i}`} className={styles.day}>
            <h2>{dayName(day)}</h2>
            <ul className={styles.grid}>
              {shots.map((item) => (
                <Tile key={item.id} item={item} choice={ownVote(item, me.id)} onOpen={openItem} />
              ))}
            </ul>
          </section>
        ))}
      </div>
      {open && current && (
        <Detail
          item={current}
          choice={ownVote(current, me.id)}
          others={otherVotes(current, me.id).map(([person, c]) => `${trip?.people.find((p) => p.id === Number(person))?.name ?? "Someone"}: ${CHOICES[c].label}`)}
          first={open.at === 0}
          last={open.at === open.ids.length - 1}
          onStep={(by) => setOpen({ ...open, at: Math.min(Math.max(0, open.at + by), open.ids.length - 1) })}
          onChoose={(choice) => vote(current.id, ownVote(current, me.id) === choice ? null : choice)}
          onClose={() => setOpen(undefined)}
        />
      )}
    </Page>
  );
}

type DetailProps = { item: Item; choice: Choice | null; others: string[]; first: boolean; last: boolean; onStep: (by: number) => void; onChoose: (choice: Choice) => void; onClose: () => void };

function Detail({ item, choice, others, first, last, onStep, onChoose, onClose }: DetailProps) {
  const [zoomedId, setZoomedId] = useState<number>();
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const start = useRef<{ x: number; y: number }>(undefined);
  const zoomed = zoomedId === item.id;
  const zoom = () => {
    setPan({ x: 0, y: 0 });
    setZoomedId(zoomed ? undefined : item.id);
  };

  useKeys((e) => {
    if (hasModifier(e)) return;
    if (e.key === "ArrowLeft") onStep(-1);
    else if (e.key === "ArrowRight") onStep(1);
    else if (e.key === " " && item.kind === "photo") zoom();
    else return;
    e.preventDefault();
  }, true);

  function lift(e: PointerEvent) {
    const from = start.current;
    start.current = undefined;
    if (!from || zoomed) return;
    const x = e.clientX - from.x;
    if (Math.abs(x) > 60 && Math.abs(x) > 2 * Math.abs(e.clientY - from.y)) onStep(x < 0 ? 1 : -1);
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
        <div className={styles.large} onPointerDown={(e) => (start.current = { x: e.clientX, y: e.clientY })} onPointerUp={lift}>
          {item.error ? (
            <p className={styles.problem}>This file couldn&apos;t be opened. {item.error}</p>
          ) : item.kind === "video" ? (
            <video key={item.id} src={fileUrl(item, "play")} poster={fileUrl(item, "frame2")} controls playsInline autoPlay muted loop />
          ) : (
            <Shot key={item.id} item={item} zoomed={zoomed} pan={pan} onPan={setPan} onTap={zoom} />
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
