"use client";

import { useCallback, useEffect, useState } from "react";
import { useSession } from "@/components/App";
import { Dialog } from "@/components/Dialog";
import { NextIcon } from "@/components/Icons";
import { Page } from "@/components/Page";
import { SpotPicker } from "@/components/SpotPicker";
import { ErrorNote, Loading } from "@/components/States";
import { Button, ButtonLink, Message, Segmented } from "@/components/ui";
import { api, fileUrl, type ApiError, type Journey, type JourneyFile, type JourneyPlace, type MadeFile, type Near, type Way } from "@/lib/api";
import { toneStyle } from "@/lib/color";
import { count, formatSize, number } from "@/lib/format";
import { useAction, useLoadWhenVisible, useTrip, useTripId } from "@/lib/hooks";
import styles from "./journey.module.css";

const WAYS: { value: Way; label: string }[] = [
  { value: "", label: "Don't say how" },
  { value: "walk", label: "On foot" },
  { value: "bike", label: "By bike" },
  { value: "car", label: "By car" },
  { value: "bus", label: "By bus" },
  { value: "train", label: "By train" },
  { value: "boat", label: "By boat" },
  { value: "plane", label: "By plane" },
];
const NEAR: { value: Near; label: string; about: string }[] = [
  { value: "near", label: "About 1 km", about: "Each photo shows somewhere in a square of about 1 km." },
  { value: "place", label: "Only the place", about: "All photos of a place show in one spot, to about 1 km." },
  { value: "exact", label: "Exact", about: "Anyone who has the file can see exactly where each photo was taken." },
];
const FILES: { what: JourneyFile; name: string; make: string; about: string }[] = [
  { what: "page", name: "Page", make: "Make the page", about: "One file with the map, the photos and the video. It opens in a browser, also without a connection." },
  { what: "tall", name: "Upright video", make: "Make the upright video", about: "1080 by 1920, for Stories and phones." },
  { what: "wide", name: "Wide video", make: "Make the wide video", about: "1920 by 1080, for a TV or a Mac." },
];
const RUNNING = ["queued", "running", "stopping"];
const long = (seconds: number) => `${Math.floor(seconds / 60)}:${String(Math.round(seconds % 60)).padStart(2, "0")}`;

export default function JourneyPage() {
  const id = useTripId();
  const { owner } = useSession();
  const { trip, busy: working, reload } = useTrip(id);
  const { busy, run } = useAction();
  const [data, setData] = useState<Journey>();
  const [error, setError] = useState<ApiError>();
  const [open, setOpen] = useState<number>();
  const [finding, setFinding] = useState<number>();
  const load = useCallback(() => {
    if (owner) void api<Journey>(`trips/${id}/journey`).then(setData, setError);
  }, [id, owner]);
  useLoadWhenVisible(load);
  const job = data?.job;
  const running = !!job && RUNNING.includes(job.state);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => !document.hidden && load(), 1500);
    return () => clearInterval(timer);
  }, [running, load]);

  const send = async (body: object) =>
    !!(await run(async () => {
      setData(await api<Journey>(`trips/${id}/journey`, body, { timeout: 60000 }));
      void reload();
      return true;
    }));
  const change = (what: object) => send({ action: "change", ...what });

  const back = { href: `/trips/${id}`, label: "trip" };
  if (!owner || !data)
    return (
      <Page title="Journey" back={back} color={trip?.color}>
        {!owner ? <p>Only the trip owner can make a journey.</p> : error ? <ErrorNote error={error} retry={load} /> : <Loading label="Loading the journey" />}
      </Page>
    );

  const inside = data.places.filter((p) => !p.out);
  const lost = inside.filter((p) => !p.placed);
  const placed = inside.length - lost.length;
  const ready = data.land && placed > 0 && !data.missing;
  const shown = data.places.find((p) => p.id === open);
  const looking = data.places.find((p) => p.id === finding);
  const near = NEAR.find((n) => n.value === data.near)!;
  const wait = busy || running || working;
  const files = FILES.filter((f) => f.what === "page" || data.video);
  const madeOf = (what: JourneyFile) => data.made.find((m) => m.what === what);
  /** The one thing to do next. */
  const next = files.find((f) => !madeOf(f.what) || madeOf(f.what)?.changed)?.what;
  return (
    <Page title="Journey" back={back} wide="medium" color={trip?.color}>
      <div className={styles.page}>
        {!data.places.length ? (
          <section className="stack">
            <p>A map that moves from place to place with the photos of each, as a page and as a video. It needs parts with a name, and photos marked Album or Share.</p>
            <ButtonLink href={`/trips/${id}/parts`}>Go to parts</ButtonLink>
          </section>
        ) : (
          <>
            {ready ? (
              <Preview trip={id} version={JSON.stringify([data.near, data.places, data.made.find((m) => m.what === "tall")?.key])} />
            ) : (
              <section className="stack">
                <p>A map that moves from place to place with the photos of each. You can keep it and send it, as a page and as a video.</p>
                {placed > 0 && !running && (
                  <>
                    <p className="muted">To draw it, this Mac asks Protomaps and Amazon for maps of the areas around your places, each about 15 km wide or more. That tells them roughly where the trip was. Nothing about your photos is sent.</p>
                    <Button kind="primary" big disabled={wait} onClick={() => void send({ action: "land" })}>
                      {data.land ? "Get the rest of the map" : "Get the map"}
                    </Button>
                  </>
                )}
              </section>
            )}
            {job && <Progress job={job} busy={busy} onStop={() => void run(async () => void (await api(`jobs/${job.id}/stop`, {}), load()))} />}
            {lost.length > 0 && (
              <Message role="status">
                <p>
                  Nothing says where {lost.map((p) => p.name).join(", ")} {lost.length === 1 ? "was" : "were"}. {lost.length === 1 ? "It's" : "They're"} left out until you say so, once.
                </p>
                <div className={styles.lost}>
                  {lost.map((p) => (
                    <Button key={p.id} disabled={wait} onClick={() => setFinding(p.id)}>
                      Say where {p.name} was
                    </Button>
                  ))}
                </div>
              </Message>
            )}

            <section aria-labelledby="places">
              <h2 id="places">Places</h2>
              <ul className={styles.places}>
                {data.places.map((p) => (
                  <li key={p.id} data-tone data-out={p.out || undefined} style={toneStyle(p.photos.find((m) => m.large)?.color ?? p.photos[0].color)}>
                    <button onClick={() => setOpen(p.id)}>
                      <span>
                        <strong className="display">{p.name}</strong>
                        {[p.when, p.out ? "left out" : count(p.photos.filter((m) => !m.out).length, "photo"), !p.out && !p.first && WAYS.find((w) => w.value && w.value === p.how)?.label.toLowerCase()].filter(Boolean).join(", ")}
                      </span>
                      <NextIcon />
                    </button>
                  </li>
                ))}
              </ul>
              {(data.left.loose > 0 || data.left.lost > 0) && (
                <p className="muted small">
                  {data.left.loose > 0 && `${count(data.left.loose, "photo is", "photos are")} in no place, but on the map where ${data.left.loose === 1 ? "it was" : "they were"} taken. `}
                  {data.left.lost > 0 && `${count(data.left.lost, "photo is", "photos are")} left out, because nothing says where ${data.left.lost === 1 ? "it was" : "they were"} taken.`}
                </p>
              )}
            </section>

            <section className="stack" aria-labelledby="near">
              <h2 id="near">What it gives away</h2>
              <p>Whoever gets the page or video sees where you were and when. Leave out a home or a friend&apos;s house. Photos near it that belong to no place then stay out too.</p>
              <Segmented label="How exact the places are" options={NEAR} value={data.near} onChange={(near) => void change({ near })} />
              <p className="muted small">{near.about}</p>
            </section>

            <section aria-labelledby="files">
              <h2 id="files">Keep or send</h2>
              <ul className={styles.files}>
                {files.map((f) => (
                  <File key={f.what} trip={id} file={f} next={f.what === next} made={madeOf(f.what)} seconds={data.seconds} disabled={wait || !ready} onMake={() => void send({ action: "make", what: f.what })} onRemove={() => void send({ action: "remove", what: f.what })} />
                ))}
              </ul>
              {!data.video && <p className="muted small">The video can only be made on a Mac for now.</p>}
              <p className="muted small">They go in the Journey folder of the trip, next to Album. Nothing is uploaded, and they don&apos;t count as copies of your photos.</p>
            </section>
          </>
        )}
      </div>
      {shown && !looking && <PlaceDialog key={shown.id} place={shown} busy={busy} change={change} onFind={() => setFinding(shown.id)} onClose={() => setOpen(undefined)} />}
      {looking && (
        <SpotPicker
          trip={id}
          place={looking}
          onClose={() => setFinding(undefined)}
          onPick={async (spot) => {
            if (await change({ part: looking.id, spot })) setFinding(undefined);
          }}
        />
      )}
    </Page>
  );
}

/** The page itself, as it would be made now, in a frame of its own. */
function Preview({ trip, version }: { trip: number; version: string }) {
  const [page, setPage] = useState<string>();
  const [error, setError] = useState<ApiError>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    api<{ page: string }>(`trips/${trip}/journey/preview`).then(
      ({ page }) => current && (setPage(page), setError(undefined)),
      (e) => current && setError(e),
    );
    return () => {
      current = false;
    };
  }, [trip, version, attempt]);
  if (error) return <ErrorNote error={error} retry={() => setAttempt(attempt + 1)} />;
  return <div className={styles.preview}>{page ? <iframe title="Preview of the journey" srcDoc={page} /> : <Loading label="Loading the preview" />}</div>;
}

function Progress({ job, busy, onStop }: { job: NonNullable<Journey["job"]>; busy: boolean; onStop: () => void }) {
  if (job.state === "failed") return <p role="alert">{job.error}</p>;
  if (job.state === "stopped") return <p role="status">Stopped. Nothing half made was left behind.</p>;
  if (!RUNNING.includes(job.state)) return null;
  const doing = job.message || (job.kind === "land" ? "Getting the map" : `Making the ${FILES.find((f) => f.what === job.what)?.name.toLowerCase()}`);
  return (
    <section className={styles.progress} aria-label="Progress">
      <p>
        <span>{doing}</span>
        <span className="muted">{job.state === "stopping" ? "Stopping" : job.state === "queued" ? "Waiting" : job.total > 0 && `${Math.floor((100 * job.done) / job.total)}%`}</span>
      </p>
      <progress aria-label={doing} max={job.total || 1} value={job.done} />
      <Button onClick={onStop} disabled={busy || job.state === "stopping"}>
        Stop
      </Button>
    </section>
  );
}

type FileProps = { trip: number; file: (typeof FILES)[number]; next: boolean; made?: MadeFile; seconds: number | null; disabled: boolean; onMake: () => void; onRemove: () => void };

function File({ trip, file, next, made, seconds, disabled, onMake, onRemove }: FileProps) {
  return (
    <li>
      <div>
        <strong>{file.name}</strong>
        <p className="muted small">
          {file.about}
          {file.what !== "page" && !made && seconds && ` ${long(seconds)} long.`}
        </p>
        {made && (
          <p className="small">
            {[made.name, formatSize(made.size), made.seconds && long(made.seconds)].filter(Boolean).join(", ")}
            {made.edited ? ". You edited it, so a new one goes next to it." : made.changed ? ". The trip changed since it was made." : ""}
          </p>
        )}
      </div>
      <div className="actions">
        {made && (
          <a className="button" href={`/api/trips/${trip}/journey/file/${file.what}?keep`} download={made.name}>
            Download
          </a>
        )}
        {(!made || made.changed || made.edited) && (
          <Button kind={next ? "primary" : "plain"} disabled={disabled} onClick={onMake} aria-label={made ? `Make the ${file.name.toLowerCase()} again` : file.make}>
            {made ? "Make again" : file.make}
          </Button>
        )}
        {made && !made.edited && (
          <Button disabled={disabled} onClick={onRemove} aria-label={`Remove the ${file.name.toLowerCase()}`}>
            Remove
          </Button>
        )}
      </div>
    </li>
  );
}

type PlaceProps = { place: JourneyPlace; busy: boolean; change: (what: object) => Promise<unknown>; onFind: () => void; onClose: () => void };

function PlaceDialog({ place, busy, change, onFind, onClose }: PlaceProps) {
  const out = place.photos.filter((m) => m.out).length;
  return (
    <Dialog title={place.name} onClose={onClose}>
      <p className="muted small">
        {place.when && `${place.when}, `}
        {count(place.photos.length, "photo")}
        {out > 0 && `, ${number(out)} left out`}
      </p>
      <Button disabled={busy} aria-pressed={place.out} onClick={() => void change({ parts: [place.id], out: !place.out })}>
        {place.out ? "Put it back in the journey" : "Leave this place out"}
      </Button>
      {!place.out && (
        <>
          {!place.first && (
            <label className="field">
              How you got here
              <select className="input" value={place.how} disabled={busy} onChange={(e) => void change({ part: place.id, how: e.target.value })}>
                {WAYS.map((w) => (
                  <option key={w.value} value={w.value}>
                    {w.label}
                  </option>
                ))}
              </select>
            </label>
          )}
          <div className="actions">
            <Button disabled={busy} onClick={onFind}>
              {place.placed ? "Move it on the map" : "Say where it was"}
            </Button>
            {place.by_hand && (
              <Button disabled={busy} onClick={() => void change({ part: place.id, spot: null })}>
                Use where the photos were
              </Button>
            )}
          </div>
          <p className="small">Press a photo to leave it out. The ones with a line open above the place.</p>
          <ul className={styles.photos}>
            {place.photos.map((m, i) => (
              <li key={m.id}>
                <button disabled={busy} aria-pressed={!m.out} aria-label={`Photo ${i + 1}, ${m.out ? "left out" : "in the journey"}`} data-large={m.large || undefined} onClick={() => void change({ media: [m.id], out: !m.out })}>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={fileUrl(m, "thumb")} alt="" loading="lazy" draggable={false} />
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      <div className="dialog-actions">
        <Button onClick={onClose}>
          Done
        </Button>
      </div>
    </Dialog>
  );
}
