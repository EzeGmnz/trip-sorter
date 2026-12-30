"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type Google, type Item, type Space, type Trip } from "@/lib/api";
import { count, formatSize, number } from "@/lib/format";
import { isActive, useAction, useLoadWhenVisible, useStore } from "@/lib/hooks";
import { Store } from "@/lib/store";
import { AddYourself } from "./AddYourself";
import { JobProgress } from "./JobProgress";
import { Problems } from "./Problems";
import { ErrorNote, Loading } from "./States";
import { Stop } from "./Stop";
import { Button } from "./ui";
import styles from "./GooglePhotos.module.css";

const POLL = 2000;
const PATIENCE = 5 * 60000;

const google = new Store(() => api<Google>("google"));

export function GooglePhotos({ trip, space, before, wait, reload }: { trip: Trip; space: Space; /** Chosen for the album, but in Google Photos already. */ before: Item[]; /** The folders have to be updated first, so this isn't the next thing to do. */ wait: boolean; reload: () => Promise<void> }) {
  const { data, error } = useStore(google);
  const { busy, run } = useAction();
  const [choosing, setChoosing] = useState(false);
  const [until, setUntil] = useState<number>();
  const [gaveUp, setGaveUp] = useState(false);
  useLoadWhenVisible(google.refresh);

  const waiting = until !== undefined && !data?.connected;
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => {
      if (Date.now() > until) {
        setUntil(undefined);
        setGaveUp(true);
      } else if (!document.hidden) void google.load();
    }, POLL);
    return () => clearInterval(timer);
  }, [waiting, until]);

  const act = (action: "setup" | "disconnect") =>
    run(async () => {
      setUntil(undefined);
      google.set({ data: await api<Google>("google", { action }) });
    });

  const setup = async () => {
    setChoosing(true);
    await act("setup");
    setChoosing(false);
  };

  const connect = () =>
    run(async () => {
      setGaveUp(false);
      await api("google", { action: "connect" });
      setUntil(Date.now() + PATIENCE);
    });

  const upload = (check = false) =>
    run(async () => {
      await api(`trips/${trip.id}/upload`, check ? { check } : {});
      await reload();
    });

  return (
    <Stop title="Google Photos" state={trip.album_verified && !trip.parts_changed ? "done" : wait ? "later" : "now"}>
      {!data && (error ? <ErrorNote error={error} retry={google.load} /> : <Loading label="Checking Google Photos" />)}
      {data && !data.configured && (
        <>
          <p>Set this up once, in about 5 minutes. Trip Sorter can only see albums it made itself, not the rest of your library.</p>
          <ol className={styles.steps}>
            <li>
              Open{" "}
              <a href="https://console.cloud.google.com/auth/overview/personal" target="_blank" rel="noreferrer">
                Google&apos;s setup for personal use
              </a>
              , signed in to the Google account that has your photos
            </li>
            <li>Choose &ldquo;Desktop app&rdquo;, continue, then choose &ldquo;Download JSON&rdquo;</li>
            <li>
              For the same project, turn on the{" "}
              <a href="https://console.cloud.google.com/apis/library/photoslibrary.googleapis.com" target="_blank" rel="noreferrer">
                Photos Library API
              </a>
            </li>
            <li>
              Come back here and pick that file
              <Button kind="primary" onClick={() => void setup()} disabled={busy}>
                Choose the downloaded file
              </Button>
              {choosing && (
                <p role="status" className="muted small">
                  A window opened on your Mac. Choose the file there to continue.
                </p>
              )}
            </li>
          </ol>
        </>
      )}
      {data?.configured && !data.connected && (
        <>
          <p>Sign in on this Mac to upload the album. Trip Sorter can only see albums it made itself, not the rest of your library.</p>
          <p className="muted">
            If you only chose photos from Google so far, first turn on the{" "}
            <a href="https://console.cloud.google.com/apis/library/photoslibrary.googleapis.com" target="_blank" rel="noreferrer">
              Photos Library API
            </a>{" "}
            for the same project.
          </p>
          <Button kind="primary" onClick={() => void connect()} disabled={busy || waiting}>
            {waiting ? "Waiting for Google" : "Sign in to Google"}
          </Button>
          <p role="status" className="muted small">
            {waiting ? "Finish signing in on your Mac, in the browser window that opened." : gaveUp ? "Google hasn't confirmed the sign-in. Try again when you're at the Mac." : ""}
          </p>
        </>
      )}
      {data?.connected && <Album trip={trip} space={space} before={before} wait={wait} busy={busy} upload={upload} />}
      {data?.connected && (
        <p className={styles.account}>
          <span className="muted small">{data.account ? `Signed in as ${data.account}` : "Signed in to Google"}</span>
          <Button kind="text" className="small" onClick={() => void act("disconnect")} disabled={busy}>
            Disconnect
          </Button>
        </p>
      )}
    </Stop>
  );
}

function Album({ trip, space, before, wait, busy, upload }: { trip: Trip; space: Space; before: Item[]; wait: boolean; busy: boolean; upload: (check?: boolean) => void }) {
  const at = trip.jobs.findIndex((j) => j.kind === "upload" && j.state === "done");
  const finishedAfter = trip.jobs.findIndex((j) => j.kind === "finish" && j.state === "done");
  // A finish after the upload changes the files, so the old result no longer describes them.
  const result = at >= 0 && (finishedAfter < 0 || finishedAfter > at) ? trip.jobs[at].result : undefined;
  const uploading = trip.jobs.some((j) => j.kind === "upload" && isActive(j));
  const active = trip.jobs.some(isActive);
  const total = result?.count ?? space.album_files;
  const there = result ? (result.uploaded ?? 0) + (result.already ?? 0) : trip.album_verified ? total : 0;
  const changed = result ? result.count !== space.album_files : !!trip.album_url && !trip.album_verified;
  const settled = trip.album_verified && !changed;

  if (uploading)
    return (
      <>
        <div className={styles.progress}>
          <JobProgress jobs={trip.jobs} kinds={["upload"]} />
        </div>
        <p className="muted">You can leave this page. The upload carries on while the Mac is awake.</p>
      </>
    );
  return (
    <>
      <div className={styles.progress}>
        <JobProgress jobs={trip.jobs} kinds={["upload"]} />
      </div>
      <div role="status" className="stack">
        {settled && (
          <p>
            <strong>
              Album confirmed in Google Photos: {number(there)} of {count(total, "file")}
            </strong>
          </p>
        )}
        {!settled && changed && <p>The album folder changed since the last upload</p>}
        {!settled && !changed && !!result?.processing && (
          <p>
            Everything is uploaded, but Google is still processing {count(result.processing, "video")}. The album isn&apos;t confirmed until {result.processing === 1 ? "it's" : "they're"} ready, which can take a while.
          </p>
        )}
        {!settled && !changed && result && !result.processing && (
          <p>
            {number(there)} of {count(total, "file")} are in Google Photos. The album isn&apos;t confirmed until all of them are.
          </p>
        )}
        {!!result?.removed && (
          <p className="muted">
            {count(result.removed, "file")} no longer in the album {result.removed === 1 ? "was" : "were"} taken out of it.
          </p>
        )}
        {!!result?.problems?.length && <Problems problems={result.problems} />}
      </div>
      {!settled && (
        <p className="muted">
          {count(space.album_files, "file")}, {formatSize(space.album)}. They upload in full quality, which counts toward your Google storage.
        </p>
      )}
      {space.titles > 0 && (
        <p className="muted">
          The album has the same order as the folder, with a title picture before {space.titles === 1 ? "its section" : `each of the ${number(space.titles)} sections`}. If you divide it another way later, the old title pictures leave the album but stay in your library, because an app can&apos;t delete them.
        </p>
      )}
      {trip.parts.length > 0 ? (
        <p className="muted">
          Each part of the trip gets its own album too: {trip.parts.map((p) => p.name).join(", ")}. The photos are only stored once. <Link href={`/trips/${trip.id}/parts`}>Edit parts</Link>
        </p>
      ) : (
        <p className="muted">
          To also have an album for each place or activity, <Link href={`/trips/${trip.id}/parts`}>split the trip into parts</Link>.
        </p>
      )}
      {settled && trip.parts_changed && <p role="status">The parts changed since the last upload.</p>}
      <div className="actions">
        {!settled && !changed && !!result?.processing && (
          <Button kind="primary" onClick={() => upload(true)} disabled={busy || active}>
            Check again
          </Button>
        )}
        {(!settled || trip.parts_changed) && !(result?.processing && !changed) && (
          <Button kind={wait ? "plain" : "primary"} onClick={() => upload()} disabled={busy || active || !space.album_files}>
            {settled ? "Update the albums" : trip.album_url || result ? "Upload again" : "Upload album"}
          </Button>
        )}
        {trip.album_url && (
          <a className="button" href={trip.album_url} target="_blank" rel="noreferrer">
            Open the album
          </a>
        )}
      </div>
      {trip.album_url && !changed && <AddYourself items={before} />}
    </>
  );
}
