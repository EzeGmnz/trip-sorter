"use client";

import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useState } from "react";
import { useSession } from "@/components/App";
import { Confirm, Dialog } from "@/components/Dialog";
import { CheckIcon } from "@/components/Icons";
import { Page } from "@/components/Page";
import { ErrorNote, Loading } from "@/components/States";
import { Button, ButtonLink, Message } from "@/components/ui";
import { api, type ApiError, type Found, type WhoAnswer } from "@/lib/api";
import { EVERYTHING, filterQuery, toggle } from "@/lib/filter";
import { count, number } from "@/lib/format";
import { useAction, useLoadWhenVisible, useTrip, useTripId } from "@/lib/hooks";
import { GLIDE } from "@/lib/motion";
import styles from "./who.module.css";

/** A face's picture is made for each ask and never kept, by the Mac or by this browser. */
const Face = ({ id }: { id: number }) => (
  // eslint-disable-next-line @next/next/no-img-element
  <img src={`/api/faces/${id}`} alt="" loading="lazy" draggable={false} />
);

export default function WhoPage() {
  const id = useTripId();
  const { owner } = useSession();
  const { trip, reload: reloadTrip } = useTrip(id);
  const [answer, setAnswer] = useState<WhoAnswer>();
  const [error, setError] = useState<ApiError>();
  const [open, setOpen] = useState<number>();
  const [choosing, setChoosing] = useState<number>();
  const [deleting, setDeleting] = useState(false);
  const { busy, run } = useAction();

  const load = useCallback(() => {
    if (owner) void api<WhoAnswer>(`trips/${id}/who`).then(setAnswer, setError);
  }, [id, owner]);
  useLoadWhenVisible(load);
  const working = answer?.job?.state === "queued" || answer?.job?.state === "running";
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(() => !document.hidden && load(), 2000);
    return () => clearInterval(timer);
  }, [working, load]);

  /** One correction. The names in the filters follow. */
  const correct = (action: string, data: object = {}) =>
    run(async () => {
      setAnswer(await api<WhoAnswer>(`trips/${id}/who`, { action, ...data }));
      await reloadTrip();
      return true;
    });

  const back = { href: `/trips/${id}`, label: "trip" };
  if (!owner)
    return (
      <Page title="People in photos" back={back}>
        <p>Only the trip owner can say who is who. You can filter by anyone they named.</p>
      </Page>
    );
  if (!answer)
    return (
      <Page title="People in photos" back={back}>
        {error ? <ErrorNote error={error} retry={load} /> : <Loading label="Loading people" />}
      </Page>
    );

  const named = answer.people.filter((p) => p.name);
  const suggested = answer.people.filter((p) => !p.name);
  const shown = answer.people.find((p) => p.id === open);
  return (
    <Page title="People in photos" back={back} color={trip?.color}>
      <div className={styles.page}>
        {!answer.on && (
          <section className="stack">
            <p>Group the photos by who is in them, then filter by person while sorting or in the grid.</p>
            <p className="muted">It all happens on this Mac. The first time, it downloads two small files that tell faces apart. Nothing about your photos is sent anywhere, and it never chooses or rejects a photo.</p>
            <Button kind="primary" big disabled={busy} onClick={() => void correct("find")}>
              Find people
            </Button>
          </section>
        )}
        {answer.on && working && (
          <section className="stack" style={{ justifyItems: "stretch" }}>
            <p className={styles.progress}>
              <span>Finding people</span>
              <span className="muted">{answer.job!.state === "queued" ? "Waiting for other tasks" : `${number(answer.job!.done)} of ${number(answer.job!.total)}`}</span>
            </p>
            <progress aria-label="Finding people" max={answer.job!.total || 1} value={answer.job!.done} />
            <p className="muted small">You can go on sorting meanwhile.</p>
          </section>
        )}
        {answer.on && !working && (answer.job?.state === "failed" || answer.left > 0) && (
          <Message
            role="status"
            actions={
              <Button disabled={busy} onClick={() => void correct("find")}>
                {answer.job?.state === "failed" ? "Try again" : "Look at them"}
              </Button>
            }
          >
            <p>{answer.job?.state === "failed" ? answer.job.error : `${count(answer.left, "photo is", "photos are")} new or changed since the last look.`}</p>
          </Message>
        )}

        {named.length > 0 && (
          <section>
            <h2>Named</h2>
            <ul className="list">
              {named.map((p) => (
                <li key={p.id}>
                  <Person person={p} onClick={() => setOpen(p.id)} />
                </li>
              ))}
            </ul>
          </section>
        )}

        {suggested.length > 0 && (
          <section>
            <h2>Who is this?</h2>
            <ul className={styles.suggested}>
              <AnimatePresence mode="popLayout" initial={false}>
                {suggested.map((p) => (
                  <motion.li key={p.id} layout="position" exit={{ opacity: 0, scale: 0.96, transition: { duration: 0.14 } }} transition={GLIDE}>
                    <Suggestion person={p} maybe={answer.people.find((o) => o.id === p.maybe)} names={named.map((n) => n.name)} busy={busy} onName={(name) => void correct("name", { who: p.id, name })} onOpen={() => setOpen(p.id)} onIgnore={() => void correct("ignore", { who: p.id })} onSame={() => void correct("merge", { who: p.id, into: p.maybe })} onChoose={() => setChoosing(p.id)} />
                  </motion.li>
                ))}
              </AnimatePresence>
            </ul>
          </section>
        )}

        {answer.on && !working && !answer.people.length && answer.job?.state === "done" && <p>Nobody shows up clearly in enough photos to suggest a group.</p>}
        {answer.on && (
          <section className="stack">
            <p className="muted small">People seen from behind or far away won&apos;t be found, and faces it isn&apos;t sure of are left out. So these won&apos;t be all the photos of someone.</p>
            <Button kind="danger" onClick={() => setDeleting(true)}>
              Delete all face data
            </Button>
          </section>
        )}
      </div>

      {shown && <PersonFaces key={shown.id} trip={id} person={shown} others={answer.people.filter((p) => p !== shown)} busy={busy} correct={correct} onClose={() => setOpen(undefined)} />}
      {suggested.some((p) => p.id === choosing) && (
        <Dialog title="Who is this?" onClose={() => setChoosing(undefined)}>
          <ul className={`list ${styles.known}`}>
            {named.map((p) => (
              <li key={p.id}>
                <Person person={p} disabled={busy} onClick={() => void correct("merge", { who: choosing, into: p.id }).then((ok) => ok && setChoosing(undefined))} />
              </li>
            ))}
          </ul>
          <Button onClick={() => setChoosing(undefined)}>Cancel</Button>
        </Dialog>
      )}
      {deleting && (
        <Confirm
          title="Delete all face data?"
          confirm="Delete"
          danger
          busy={busy}
          onClose={() => setDeleting(false)}
          onConfirm={() =>
            void run(async () => {
              await api("faces", {}, { method: "DELETE" });
              setDeleting(false);
              load();
              await reloadTrip();
            })
          }
        >
          <p>This removes every face, group and name, for {trip ? "every trip, not only this one" : "every trip"}. Your photos and choices stay as they are.</p>
        </Confirm>
      )}
    </Page>
  );
}

const Person = ({ person, disabled, onClick }: { person: Found; disabled?: boolean; onClick: () => void }) => (
  <button className={styles.person} disabled={disabled} onClick={onClick}>
    <Face id={person.faces[0]} />
    <strong>{person.name}</strong>
    <span className="muted small">{count(person.media, "photo")}</span>
  </button>
);

type SuggestionProps = { person: Found; maybe?: Found; names: string[]; busy: boolean; onName: (name: string) => void; onOpen: () => void; onIgnore: () => void; onSame: () => void; onChoose: () => void };

function Suggestion({ person, maybe, names, busy, onName, onOpen, onIgnore, onSame, onChoose }: SuggestionProps) {
  const [name, setName] = useState("");
  return (
    <form
      className={styles.card}
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim()) onName(name);
      }}
    >
      <button type="button" className={styles.faces} onClick={onOpen} aria-label={`See all ${count(person.media, "photo")}`}>
        {person.faces.map((f) => (
          <Face key={f} id={f} />
        ))}
      </button>
      {maybe && (
        <div className={styles.maybe}>
          <Face id={maybe.faces[0]} />
          <span>{maybe.name ? `Is this also ${maybe.name}?` : `Is this the same person, from ${count(maybe.media, "other photo")}?`}</span>
          <Button type="button" disabled={busy} onClick={onSame}>
            Same person
          </Button>
        </div>
      )}
      <div className={styles.name}>
        <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Name" aria-label="Name" maxLength={60} autoComplete="off" list={`names-${person.id}`} />
        {/* Choosing a name that's already there joins the two. */}
        <datalist id={`names-${person.id}`}>
          {names.map((n) => (
            <option key={n} value={n} />
          ))}
        </datalist>
        <Button kind="primary" disabled={busy || !name.trim()}>
          Save
        </Button>
      </div>
      {names.length > 0 && (
        <Button type="button" className={styles.choose} disabled={busy} onClick={onChoose}>
          Choose someone you named
        </Button>
      )}
      <Button type="button" kind="text" disabled={busy} onClick={onIgnore}>
        Don&apos;t show this person
      </Button>
    </form>
  );
}

type PersonProps = { trip: number; person: Found; others: Found[]; busy: boolean; correct: (action: string, data?: object) => Promise<boolean | undefined>; onClose: () => void };

/** Every face of one person, to take out the wrong ones or give them to someone else. */
function PersonFaces({ trip, person, others, busy, correct, onClose }: PersonProps) {
  const { notify } = useSession();
  const [faces, setFaces] = useState<{ id: number; media: number }[]>();
  const [picked, setPicked] = useState<number[]>([]);
  const [name, setName] = useState(person.name);
  const load = useCallback(() => {
    api<{ faces: { id: number; media: number }[] }>(`trips/${trip}/who/${person.id}`).then(({ faces: all }) => setFaces(all), notify);
  }, [trip, person.id, notify]);
  useEffect(load, [load]);

  async function change(action: string, data: object = {}) {
    if (!(await correct(action, { faces: picked, ...data }))) return;
    setPicked([]);
    if (picked.length === faces?.length) onClose();
    else load();
  }
  const title = person.name || "Not named yet";
  return (
    <Dialog title={title} onClose={onClose}>
      <form
        className={styles.name}
        onSubmit={(e) => {
          e.preventDefault();
          void correct("name", { who: person.id, name }).then((ok) => ok && onClose());
        }}
      >
        <input className="input" value={name} onChange={(e) => setName(e.target.value)} aria-label="Name" placeholder="Name" maxLength={60} autoComplete="off" />
        <Button disabled={busy || !name.trim() || name.trim() === person.name}>Save</Button>
      </form>
      <p className="muted small">Tap the ones that aren&apos;t {person.name || "this person"}.</p>
      <ul className={styles.all}>
        {faces?.map((f, i) => (
          <li key={f.id}>
            <button aria-pressed={picked.includes(f.id)} aria-label={`Face ${i + 1}`} onClick={() => setPicked(toggle(picked, f.id))}>
              <Face id={f.id} />
              {picked.includes(f.id) && (
                <span>
                  <CheckIcon />
                </span>
              )}
            </button>
          </li>
        ))}
      </ul>
      {picked.length > 0 ? (
        <div className="stack">
          <div className="actions">
            <Button disabled={busy} onClick={() => void change("remove")}>
              Take out {picked.length}
            </Button>
            <Button disabled={busy} onClick={() => void change("split")}>
              Make a new person
            </Button>
          </div>
          {others.length > 0 && (
            <label className="field">
              Move to
              <select className="input" value="" disabled={busy} onChange={(e) => void change("move", { into: Number(e.target.value) })}>
                <option value="">Choose someone</option>
                {others.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.name || `Not named, ${count(o.media, "photo")}`}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
      ) : (
        <div className="stack">
          {others.length > 0 && (
            <label className="field">
              The same person as
              <select className="input" value="" disabled={busy} onChange={(e) => void correct("merge", { who: person.id, into: Number(e.target.value) }).then((ok) => ok && onClose())}>
                <option value="">Choose someone</option>
                {others.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.name || `Not named, ${count(o.media, "photo")}`}
                  </option>
                ))}
              </select>
            </label>
          )}
          <div className="actions">
            {person.name && <ButtonLink href={`/trips/${trip}/grid?${filterQuery({ ...EVERYTHING, who: [person.id] }, EVERYTHING)}`}>See the photos</ButtonLink>}
            <Button onClick={onClose}>Done</Button>
          </div>
        </div>
      )}
    </Dialog>
  );
}
