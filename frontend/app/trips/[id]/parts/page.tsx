"use client";

import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useSession } from "@/components/App";
import { Confirm, Dialog } from "@/components/Dialog";
import { Page } from "@/components/Page";
import { PartsMap } from "@/components/PartsMap";
import { ErrorNote, Loading } from "@/components/States";
import { Dot, TripMap } from "@/components/TripMap";
import { Button, ButtonLink, Message } from "@/components/ui";
import { api, fileUrl, type ApiError, type MapAnswer, type PartsAnswer, type TripPart } from "@/lib/api";
import { toneStyle } from "@/lib/color";
import { EVERYTHING, filterQuery, NO_PART } from "@/lib/filter";
import { behind, clock, count, daysInShort } from "@/lib/format";
import { useLoadWhenVisible, useParts, useTrip, useTripId } from "@/lib/hooks";
import { GLIDE, reducedMotion } from "@/lib/motion";
import styles from "./parts.module.css";

const Shots = ({ part, few }: { part: TripPart; few?: boolean }) =>
  part.photos.slice(0, few ? 1 : 4).map((m) => (
    // eslint-disable-next-line @next/next/no-img-element
    <img key={m.id} src={fileUrl(m, "thumb")} alt="" loading="lazy" draggable={false} />
  ));

/** When it was. One within a day also says the hours, because a day can have several. */
const when = (part: TripPart) => [daysInShort(part.days), part.days.length === 1 && `${clock(part.from)} to ${clock(part.to)}`].filter(Boolean).join(", ");

/** Why these photos are together, where that isn't plain from when they were taken. */
const WHY: Partial<Record<TripPart["why"], string>> = {
  base: "You were here on several days, for a short time each. It may be where you stayed.",
  break: "A long break split it from what else you did in this spot that day.",
  time: "Nothing says where this was, so it goes by the breaks between photos.",
};

export default function PartsPage() {
  const id = useTripId();
  const { owner } = useSession();
  const { trip, busy: working } = useTrip(id);
  const [answer, setAnswer] = useState<PartsAnswer>();
  const [error, setError] = useState<ApiError>();
  const [open, setOpen] = useState<number>();
  const { change, busy } = useParts(id);

  const load = useCallback(() => {
    if (owner) void api<PartsAnswer>(`trips/${id}/parts`).then(setAnswer, setError);
  }, [id, owner]);
  useLoadWhenVisible(load);
  const finding = answer?.job?.state === "queued" || answer?.job?.state === "running";
  useEffect(() => {
    if (!finding) return;
    const timer = setInterval(() => !document.hidden && load(), 1000);
    return () => clearInterval(timer);
  }, [finding, load]);

  const correct = async (...args: Parameters<typeof change>) => {
    const next = await change(...args);
    if (next) setAnswer(next);
    return !!next;
  };

  const back = { href: `/trips/${id}`, label: "trip" };
  const gridOf = (part: number) => `/trips/${id}/grid?${filterQuery({ ...EVERYTHING, part: [part] }, EVERYTHING)}`;
  if (!owner)
    return (
      <Page title="Parts" back={back}>
        <p>Only the trip owner can change the parts. You can filter by any of them.</p>
      </Page>
    );
  if (!answer)
    return (
      <Page title="Parts" back={back}>
        {error ? <ErrorNote error={error} retry={load} /> : <Loading label="Loading parts" />}
      </Page>
    );

  const named = answer.parts.filter((p) => p.name);
  const suggested = answer.parts.filter((p) => !p.name);
  const shown = answer.parts.find((p) => p.id === open);
  return (
    <Page title="Parts" back={back} color={trip?.color}>
      <div className={styles.page}>
        {!answer.on && !finding && (
          <section className="stack">
            <p>Split the trip into places and activities, like Sintra. A part can cover several days, or a few hours of one.</p>
            <p className="muted">
              {answer.places
                ? "This Mac groups the photos by where and when they were taken. To name each place, it sends Apple the middle of it, to within about 100 m. To show where they were, it asks Apple for maps of those areas. No photos are sent."
                : "None of these photos say where they were taken, so this Mac can only go by the breaks between them, and you name each part. Photos from a phone usually have the place."}
            </p>
            <Button kind="primary" big disabled={busy || working} onClick={() => void correct("find")}>
              Find the parts
            </Button>
          </section>
        )}
        {finding && <Loading label="Finding the parts of the trip" />}
        {!finding && answer.job?.state === "failed" && (
          <Message
            role="alert"
            actions={
              <Button disabled={busy || working} onClick={() => void correct("find")}>
                Try again
              </Button>
            }
          >
            <p>{answer.job.error}</p>
          </Message>
        )}

        {!finding && answer.on && answer.places && answer.parts.length > 0 && (
          <PartsMap
            trip={id}
            parts={answer.parts}
            nameOf={(p) => p.name || when(p)}
            onOpen={(p) => (p.name ? setOpen(p.id) : document.getElementById(`suggestion-${p.id}`)?.scrollIntoView({ block: "center", behavior: reducedMotion() ? "auto" : "smooth" }))}
          />
        )}
        {!finding && answer.clocks.length > 0 && (
          <p className="muted small">
            {answer.clocks.map((c) => `The clock of ${c.camera} looks ${behind(c.minutes)}`).join(". ")}. That was taken into account here. The times of the photos stay as they are, until you <Link href={`/trips/${id}/clock`}>fix the clock</Link>.
          </p>
        )}

        {named.length > 0 && (
          <ul className={styles.parts} aria-label="Parts of the trip">
            {named.map((p) => (
              <li key={p.id} data-tone style={toneStyle(p.photos[0]?.color)}>
                <button className={styles.part} onClick={() => setOpen(p.id)}>
                  <span>
                    <strong className="display">{p.name}</strong>
                    <span>{when(p)}</span>
                    <span>{count(p.count, "item")}</span>
                  </span>
                  <Shots part={p} few />
                </button>
              </li>
            ))}
          </ul>
        )}

        {!finding && suggested.length > 0 && (
          <section>
            <h2>What was this?</h2>
            <ul className={styles.suggested}>
              <AnimatePresence mode="popLayout" initial={false}>
                {suggested.map((p) => (
                  <motion.li key={p.id} id={`suggestion-${p.id}`} layout="position" exit={{ opacity: 0, scale: 0.96, transition: { duration: 0.14 } }} transition={GLIDE}>
                    <Suggestion part={p} names={named.map((n) => n.name)} busy={busy} onName={(name) => void correct("name", { part: p.id, name })} onRemove={() => void correct("remove", { part: p.id })} />
                  </motion.li>
                ))}
              </AnimatePresence>
            </ul>
          </section>
        )}

        {!finding && (answer.on || answer.parts.length > 0) && (
          <section className="stack">
            {!answer.parts.length && <p>No place or longer stop stood out. You can make a part yourself.</p>}
            <p className="muted small">To make a part or move photos, select them in the grid and press Part. What you change stays, also when more photos are added. Looking again starts over with the rest.</p>
            <div className="actions">
              {answer.left > 0 && <ButtonLink href={gridOf(NO_PART)}>See {count(answer.left, "item")} in no part</ButtonLink>}
              <Button disabled={busy || working} onClick={() => void correct("find")}>
                Look again
              </Button>
            </div>
          </section>
        )}
      </div>
      {shown && (
        <PartDialog
          key={shown.id}
          part={shown}
          mapOf={answer.on && answer.places ? id : undefined}
          others={named.filter((p) => p !== shown)}
          busy={busy}
          grid={gridOf(shown.id)}
          onClose={() => setOpen(undefined)}
          correct={async (action, data) => (await correct(action, data)) && setOpen(undefined)}
          trip={trip?.name ?? "the trip"}
        />
      )}
    </Page>
  );
}

function Suggestion({ part, names, busy, onName, onRemove }: { part: TripPart; names: string[]; busy: boolean; onName: (name: string) => void; onRemove: () => void }) {
  const [name, setName] = useState("");
  return (
    <form
      className={styles.card}
      data-tone
      style={toneStyle(part.photos[0]?.color)}
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim()) onName(name);
      }}
    >
      <div className={styles.shots}>
        <Shots part={part} />
      </div>
      <p>
        <strong>{when(part)}</strong>{" "}
        <span className={`small ${styles.soft}`}>
          {count(part.count, "item")}
          {part.near && `, near ${part.near}`}
        </span>
      </p>
      {WHY[part.why] && <p className={`small ${styles.soft}`}>{WHY[part.why]}</p>}
      <div className={styles.name}>
        <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Place or activity" aria-label={`Name for ${when(part)}`} maxLength={80} autoComplete="off" list={`names-${part.id}`} />
        {/* Choosing a name that's already there joins the two. */}
        <datalist id={`names-${part.id}`}>
          {[...new Set([...(part.near ? [part.near] : []), ...names])].map((n) => (
            <option key={n} value={n} />
          ))}
        </datalist>
        <Button kind="primary" disabled={busy || !name.trim()}>
          Save
        </Button>
      </div>
      <Button type="button" kind="text" disabled={busy} onClick={onRemove}>
        Not a part
      </Button>
    </form>
  );
}

/** How many photos of a part know where they were, so the map isn't taken for more than it is. */
const placesOf = ({ own = 0, lent = 0, none = 0 }: MapAnswer) =>
  [
    own ? `${count(own, "item says", "items say")} where ${own === 1 ? "it was" : "they were"} taken.` : "None of these say where they were taken.",
    lent && `${count(lent, "item has", "items have")} the place of another from around the same time, marked with a ring.`,
    none && `${count(none, "item isn't", "items aren't")} on the map, because nothing says where.`,
  ]
    .filter(Boolean)
    .join(" ");

type DialogProps = { part: TripPart; /** The trip, when it can be shown on a map. */ mapOf?: number; others: TripPart[]; trip: string; busy: boolean; grid: string; correct: (action: "name" | "merge" | "remove", data: object) => Promise<unknown>; onClose: () => void };

function PartDialog({ part, mapOf, others, trip, busy, grid, correct, onClose }: DialogProps) {
  const [name, setName] = useState(part.name);
  const [removing, setRemoving] = useState(false);
  const album = part.album ? " Its album in Google Photos stays there until you delete it, because an app can't." : "";
  if (removing)
    return (
      <Confirm title={`Remove ${part.name}?`} confirm="Remove part" busy={busy} onClose={() => setRemoving(false)} onConfirm={() => void correct("remove", { part: part.id })}>
        <p>
          Its {count(part.count, "photo")} stay in {trip}, with your choices as they are.{album}
        </p>
      </Confirm>
    );
  return (
    <Dialog title={part.name} onClose={onClose}>
      <p className="muted small">
        {when(part)}, {count(part.count, "item")}
      </p>
      {mapOf && (
        <TripMap trip={mapOf} ask={`part=${part.id}`} label={`Map of ${part.name}`} pin={(p) => <Dot pin={p} />}>
          {(answer) => <p className="muted small">{placesOf(answer)}</p>}
        </TripMap>
      )}
      <form
        className={styles.name}
        onSubmit={(e) => {
          e.preventDefault();
          void correct("name", { part: part.id, name });
        }}
      >
        <input className="input" value={name} onChange={(e) => setName(e.target.value)} aria-label="Name" maxLength={80} autoComplete="off" />
        <Button disabled={busy || !name.trim() || name.trim() === part.name}>Save</Button>
      </form>
      {others.length > 0 && (
        <label className="field">
          Join with
          <select className="input" value="" disabled={busy} onChange={(e) => void correct("merge", { part: part.id, into: Number(e.target.value) })}>
            <option value="">Choose a part</option>
            {others.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        </label>
      )}
      <div className="actions">
        <ButtonLink href={grid}>See the photos</ButtonLink>
        {part.album && (
          <a className="button" href={part.album} target="_blank" rel="noreferrer">
            Open its album
          </a>
        )}
        <Button kind="danger" disabled={busy} onClick={() => setRemoving(true)}>
          Remove
        </Button>
      </div>
      <div className="dialog-actions">
        {/* Not the name, which would bring up a phone's keyboard. */}
        <Button data-autofocus onClick={onClose}>
          Done
        </Button>
      </div>
    </Dialog>
  );
}
