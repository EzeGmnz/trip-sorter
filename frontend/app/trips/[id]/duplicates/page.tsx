"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useLayoutEffect, useRef, useState } from "react";
import { SaveStatus, useSession } from "@/components/App";
import { pressed, release } from "@/components/ChoiceBar";
import { BackIcon, CheckIcon, NextIcon, RotateIcon, UndoIcon, ZoomIcon } from "@/components/Icons";
import { nextZoom, Shot } from "@/components/Photo";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { api, fileUrl, type Item, type SetUndo } from "@/lib/api";
import { clock, number } from "@/lib/format";
import { hasModifier, isUndo, useAction, useKeys, useMedia, useQuery, useReloadAfterJobs, useSize, useTrip, useTripId, useTurn } from "@/lib/hooks";
import { groupsOf, ownVote, sharpest } from "@/lib/media";
import { leaveSettled, reseat, type Settled } from "@/lib/sets";
import { isZoomed, WHOLE } from "@/lib/zoom";
import styles from "./duplicates.module.css";

const TILE_FOOTER = 48;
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

export default function DuplicatesPage() {
  const id = useTripId();
  const { me, owner, queue, notify } = useSession();
  const { items, groups: settled, error, reload } = useMedia(id);
  const { trip } = useTrip(id);
  useReloadAfterJobs(trip, reload);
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
  const [kept, setKept] = useState<Record<number, number[]>>({});
  const [shown, setShown] = useState<number>();
  const [choice, setChoice] = useState<"album" | "share">("album");
  const [view, setView] = useState(WHOLE);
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
  const idsFor = (everything: boolean) => groups.filter((g) => everything || !g.resolved).map((g) => g.id);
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
      groups.filter((g) => !g.resolved).map((g) => g.id),
    );
    if (moved) {
      setList(moved.list);
      setAt(moved.at);
    }
  }

  const group = groups.find((g) => g.id === list?.[at]);
  const keep = group ? (kept[group.id] ?? group.items.filter((m) => ["share", "album"].includes(ownVote(m, me.id) ?? "")).map((m) => m.id)) : [];
  const best = group && sharpest(group.items);
  const active = group && (group.items.find((m) => m.id === shown) ?? group.items[0]);
  const single = room.w < 700 || room.h < 400;

  function leave() {
    if (window.history.length > 1) router.back();
    else router.replace(`/trips/${id}/sort`);
  }

  function go(to: number) {
    if (!list) return;
    if (visiting) return leave();
    if (wanted) write("");
    setAt(Math.min(Math.max(0, to), list.length));
    setView(WHOLE);
    setShown(undefined);
  }

  function filter(everything: boolean) {
    if (wanted) write("");
    setAll(everything);
    setList(idsFor(everything));
    setAt(0);
    setView(WHOLE);
  }

  function toggle(itemId: number) {
    if (!group) return;
    setKept({ ...kept, [group.id]: keep.includes(itemId) ? keep.filter((k) => k !== itemId) : [...keep, itemId] });
  }

  function confirm(ids: number[]) {
    if (!group || busy) return;
    void run(async () => {
      // A vote still waiting to be saved would otherwise land after this and change it back.
      if (!(await queue.flush())) return notify("Some earlier choices aren't saved yet. Try again in a moment.");
      const { undo } = await api<{ undo: SetUndo }>(`trips/${id}/groups/${group.id}`, { keep: ids, choice }, SOON);
      const set = { group: group.id, undo, at: Number(query.get("at")) || group.items[0].id };
      setKept((k) => ({ ...k, [group.id]: ids }));
      if (visiting) leaveSettled(id, set);
      else setHistory((all) => [...all, set]);
      // Sorting should already show the result when it comes back.
      if (visiting) await reload();
      go(at + 1);
      if (!visiting) await reload();
    });
  }

  function undo() {
    const last = history.at(-1);
    if (!last || !list || busy) return;
    void run(async () => {
      if (!(await queue.flush())) return notify("Some earlier choices aren't saved yet. Try again in a moment.");
      await api(`trips/${id}/groups/${last.group}`, { undo: last.undo }, SOON);
      setHistory((all) => all.filter((s) => s !== last));
      await reload();
      setView(WHOLE);
      setShown(undefined);
      // What was ticked stays ticked, so a slip takes one press to put right.
      if (!list.includes(last.group)) setList([last.group, ...list]);
      setAt(Math.max(0, list.indexOf(last.group)));
    });
  }

  /** The one being looked at: under the pointer, reached with Tab, or the only one showing. */
  function turnThis() {
    const tile = document.querySelector<HTMLElement>("li[data-shot]:hover, li[data-shot]:focus-within");
    const itemId = single ? active?.id : Number(tile?.dataset.shot);
    if (itemId) void turn([itemId], 1);
  }

  const zoomed = isZoomed(view);
  const zoom = () => setView(nextZoom(view));

  function step(by: number) {
    if (!group || !active) return;
    const next = group.items[group.items.indexOf(active) + by];
    if (next) setShown(next.id);
  }

  useKeys((e) => {
    if (isUndo(e)) {
      e.preventDefault();
      return undo();
    }
    if (hasModifier(e) || !group || e.repeat) return;
    const position = Number(e.key);
    if (position >= 1 && position <= group.items.length) {
      toggle(group.items[position - 1].id);
      setShown(group.items[position - 1].id);
    } else if (e.key === "Enter" && keep.length) confirm(keep);
    else if (e.key === "ArrowRight") go(at + 1);
    else if (e.key === "ArrowLeft") go(at - 1);
    else if (e.key === " ") zoom();
    else if (e.key.toLowerCase() === "r") turnThis();
    else if (e.key === "Escape" && zoomed) setView(WHOLE);
    else if (e.key === "Escape" && visiting) leave();
    else return;
    e.preventDefault();
  });

  const rejected = group ? group.items.length - keep.length : 0;
  const action = !keep.length ? "Choose what to keep" : rejected ? `Keep ${keep.length}, reject ${rejected}` : `Keep all ${keep.length}`;

  const keepButton = (item: Item) => (
    <button
      className={styles.keep}
      aria-pressed={keep.includes(item.id)}
      aria-label={`Keep ${item.file}`}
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
    <button className={`icon ${styles.turn}`} aria-label={`Turn ${item.file} right`} aria-keyshortcuts="r" onClick={pressed(() => void turn([item.id], 1))}>
      <RotateIcon />
    </button>
  );
  const undoButton = !visiting && (
    <button className="icon" aria-label="Undo the last set" aria-keyshortcuts="z" disabled={!history.length || busy} onClick={pressed(undo)}>
      <UndoIcon />
    </button>
  );

  return (
    <main className={styles.screen}>
      <header className={styles.top}>
        {visiting ? (
          <button className="icon" onClick={leave} aria-label="Back to sorting">
            <BackIcon />
          </button>
        ) : (
          <Link className="icon" href={`/trips/${id}`} aria-label="Back to trip">
            <BackIcon />
          </Link>
        )}
        <h1>Duplicates</h1>
        <SaveStatus />
        {!visiting && !!list?.length && at < list.length && (
          <span className={styles.progress}>
            {number(at + 1)} of {number(list.length)}
          </span>
        )}
        {!visiting && (
          <div className={styles.switch} role="group" aria-label="Show">
            <button aria-pressed={!all} onClick={() => filter(false)}>
              To do
            </button>
            <button aria-pressed={all} onClick={() => filter(true)}>
              All
            </button>
          </div>
        )}
      </header>

      <div ref={stage} className={styles.stage}>
        {!items && (error ? <ErrorNote error={error} retry={reload} /> : <Loading label="Loading photos" />)}
        {items && list && !group && (
          <Empty title={groups.length ? "Nothing left to choose" : "No similar shots found"}>
            <p className="muted">{groups.length ? "You've been through every set of similar shots here." : "When several shots of the same moment turn up, you can pick the best one here."}</p>
            {history.length > 0 && (
              <button className="button" onClick={undo} disabled={busy}>
                Undo the last set
              </button>
            )}
            <Link className="button primary" href={`/trips/${id}`}>
              Back to trip
            </Link>
          </Empty>
        )}
        {group && active && room.w > 0 && single && (
          <div className={styles.single}>
            <div className={styles.photo}>
              <Shot item={active} like={group.items[0]} view={view} onView={setView} onTap={zoom} swipe={{ move: () => {}, cancel: () => {}, end: (by) => Math.abs(by.x) > 40 && Math.abs(by.x) > Math.abs(by.y) && step(by.x < 0 ? 1 : -1) }} />
            </div>
            <div className={styles.caption}>
              {keepButton(active)}
              {active.id === best && <span>Sharpest</span>}
              <span className={`muted ${styles.when}`}>{clock(active.taken)}</span>
              {turnButton(active)}
            </div>
            <ul className={styles.strip}>
              {group.items.map((item, i) => (
                <li key={item.id}>
                  <button aria-current={item === active || undefined} aria-label={`Show shot ${i + 1}${keep.includes(item.id) ? ", kept" : ""}${item.id === best ? ", sharpest" : ""}`} onClick={() => setShown(item.id)}>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={fileUrl(item, "thumb")} alt="" draggable={false} />
                    {keep.includes(item.id) && (
                      <span className={styles.mark}>
                        <CheckIcon />
                      </span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {group && room.w > 0 && !single && (
          <ul className={styles.tiles} style={{ gridTemplateColumns: `repeat(${bestColumns(group.items, room)}, minmax(0, 1fr))` }}>
            {group.items.map((item, i) => (
              <li key={item.id} data-shot={item.id} className={keep.includes(item.id) ? styles.kept : undefined}>
                <div className={styles.photo}>
                  <Shot item={item} like={group.items[0]} view={view} onView={setView} onTap={() => toggle(item.id)} />
                </div>
                <div className={styles.caption}>
                  {keepButton(item)}
                  {item.id === best && <span>Sharpest</span>}
                  {i < 9 && <kbd className="muted">{i + 1}</kbd>}
                  {turnButton(item)}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {group && (
        <footer className={styles.bottom}>
          <div className={styles.tools}>
            {!visiting && (
              <button className="icon" aria-label="Previous set" disabled={at === 0} onClick={() => go(at - 1)}>
                <BackIcon />
              </button>
            )}
            {undoButton}
            {/* A single photo zooms with a tap, as it does while sorting. */}
            {!single && (
              <button className="icon" aria-label={zoomed ? "Zoom out" : "Zoom in on the subject"} aria-pressed={zoomed} onClick={pressed(zoom)}>
                <ZoomIcon />
              </button>
            )}
            <div className={styles.switch} role="group" aria-label="Put kept shots in">
              {(["album", "share"] as const).map((c) => (
                <button key={c} aria-pressed={choice === c} onClick={() => setChoice(c)}>
                  {c === "album" ? "Album" : "Share"}
                </button>
              ))}
            </div>
            <button className="text-button" disabled={busy} onClick={() => confirm([])}>
              Reject all
            </button>
            {!visiting && (
              <button className="icon" aria-label={group.resolved ? "Next set" : "Skip this set"} onClick={() => go(at + 1)}>
                <NextIcon />
              </button>
            )}
          </div>
          <button className={`button primary ${styles.confirm}`} disabled={!keep.length || busy} onClick={() => confirm(keep)}>
            {action}
          </button>
        </footer>
      )}
    </main>
  );
}
