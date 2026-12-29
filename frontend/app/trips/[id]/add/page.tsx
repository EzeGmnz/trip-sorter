"use client";

import { useState } from "react";
import { useSession } from "@/components/App";
import { Dialog } from "@/components/Dialog";
import { JobProgress } from "@/components/JobProgress";
import { Page } from "@/components/Page";
import { Problems } from "@/components/Problems";
import { ErrorNote, Loading } from "@/components/States";
import { Button, ButtonLink } from "@/components/ui";
import { api, type Device, type JobResult, type SourceKind } from "@/lib/api";
import { count, howMany } from "@/lib/format";
import { isActive, useAction, useTrip, useTripId } from "@/lib/hooks";
import styles from "./add.module.css";

type Import = { kind: SourceKind; location: string; label?: string; managed?: boolean };

const KIND: Record<SourceKind, string> = { folder: "Folder", card: "Card", camera: "Camera", takeout: "Google Takeout", google: "Google Photos" };

export default function AddPage() {
  const id = useTripId();
  const { owner } = useSession();
  const { trip, error, reload } = useTrip(id);
  const { busy, run } = useAction();
  const [looking, setLooking] = useState(false);
  const [devices, setDevices] = useState<Device[]>();
  const [choosing, setChoosing] = useState("");
  const [folder, setFolder] = useState<string>();
  const back = { href: `/trips/${id}`, label: "trip" };

  if (!owner)
    return (
      <Page title="Add photos" back={back}>
        <p>Only the trip owner can add photos.</p>
      </Page>
    );
  if (!trip)
    return (
      <Page title="Add photos" back={back}>
        {error ? <ErrorNote error={error} retry={reload} /> : <Loading label="Loading trip" />}
      </Page>
    );

  const start = (source: Import) =>
    run(async () => {
      await api(`trips/${id}/import`, source);
      await reload();
    });

  async function look() {
    setLooking(true);
    setDevices(undefined);
    await run(async () => setDevices((await api<{ devices: Device[] }>("connected")).devices));
    setLooking(false);
  }

  /** Opens the Mac's own window and waits for a choice. */
  async function choose(what: "folder" | "takeout-folder" | "zip") {
    setChoosing(what);
    await run(async () => {
      const { path } = await api<{ path: string }>("choose", { zip: what === "zip" });
      if (!path) return;
      if (what === "folder") setFolder(path);
      else await start({ kind: "takeout", location: path });
    });
    setChoosing("");
  }

  const running = trip.jobs.some((j) => isActive(j) && (j.kind === "import" || j.kind === "analyze"));
  const last = trip.jobs.find((j) => j.kind === "import" && j.state === "done");
  const live = trip.jobs.find((j) => j.kind === "analyze" && j.state === "done")?.result.live ?? 0;
  const blocked = busy || !!choosing;

  return (
    <Page title="Add photos" back={back}>
      <JobProgress jobs={trip.jobs} kinds={["import", "analyze"]} />
      {!running && last && <Result result={last.result} live={live} tripId={id} />}
      {choosing && (
        <p role="status" className={styles.waiting}>
          A window opened on your Mac. Choose there to continue.
        </p>
      )}

      <section className={styles.way}>
        <h2>Camera or card</h2>
        <p className="muted">Plug it into the Mac and turn it on. Files are copied into this trip and checked.</p>
        <Button onClick={() => void look()} disabled={looking}>
          {looking ? "Looking" : "Look for a camera or card"}
        </Button>
        <div role="status">
          {looking && <p className="muted small">This takes a few seconds.</p>}
          {devices?.length === 0 && <p>Nothing found. Check the cable, turn the camera on, then look again.</p>}
        </div>
        {!!devices?.length && (
          <ul className={`rows ${styles.wide}`}>
            {devices.map((d) => (
              <li key={d.id}>
                <span>
                  {d.name} <span className="muted small">{KIND[d.kind]}</span>
                </span>
                <Button disabled={blocked} onClick={() => void start({ kind: d.kind, location: d.id, label: d.name })} aria-label={`Import from ${d.name}`}>
                  Import
                </Button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className={styles.way}>
        <h2>Folder on this Mac</h2>
        <p className="muted">You can copy the photos into the trip, or use them where they are.</p>
        <Button onClick={() => void choose("folder")} disabled={blocked}>
          Choose a folder
        </Button>
      </section>

      <section className={styles.way}>
        <h2>Google Takeout</h2>
        <p className="muted">
          Google no longer lets apps browse your library, so to bring in a whole album, download it from{" "}
          <a href="https://takeout.google.com" target="_blank" rel="noreferrer">
            takeout.google.com
          </a>{" "}
          first.
        </p>
        <div className="actions">
          <Button onClick={() => void choose("zip")} disabled={blocked}>
            Choose a zip
          </Button>
          <Button onClick={() => void choose("takeout-folder")} disabled={blocked}>
            Choose a folder of zips
          </Button>
        </div>
      </section>

      {trip.sources.length > 0 && (
        <section className={styles.way}>
          <h2>Already added</h2>
          <ul className={`rows ${styles.wide}`}>
            {trip.sources.map((s) => (
              <li key={s.id} className={styles.source}>
                <span>
                  {s.label}
                  <br />
                  <span className="muted small">
                    {KIND[s.kind]}, {s.managed ? "copied into this trip" : "used where it is"}
                  </span>
                </span>
                <span>{count(s.count, "item")}</span>
                {s.problems.length > 0 && <Problems problems={s.problems} />}
              </li>
            ))}
          </ul>
        </section>
      )}

      {folder && (
        <Dialog title="How should this trip use the folder?" onClose={() => setFolder(undefined)}>
          <p className={`muted small ${styles.path}`}>{folder}</p>
          {[
            { managed: true, title: "Copy into this trip", text: "Makes a checked copy in the trip's folder. Needs space on the Mac." },
            { managed: false, title: "Use where they are, never moved", text: "Takes no extra space. The files are never moved, renamed or deleted." },
          ].map((way) => (
            <button
              key={way.title}
              className={styles.option}
              disabled={busy}
              onClick={() => {
                setFolder(undefined);
                void start({ kind: "folder", location: folder, managed: way.managed });
              }}
            >
              <strong>{way.title}</strong>
              <span className="muted small">{way.text}</span>
            </button>
          ))}
          <div className="dialog-actions">
            <Button onClick={() => setFolder(undefined)}>Cancel</Button>
          </div>
        </Dialog>
      )}
    </Page>
  );
}

function Result({ result, live, tripId }: { result: JobResult; live: number; tripId: number }) {
  const left = howMany(result.problems?.filter((p) => p.left));
  const failed = howMany(result.problems) - left;
  return (
    <div className={styles.result} role="status">
      <p>
        {result.added ? `Added ${count(result.added, "item")}.` : "Nothing new to add."}
        {!!result.duplicates && ` Left out ${count(result.duplicates, "exact copy", "exact copies")}.`}
        {failed > 0 && ` ${count(failed, "file")} had a problem.`}
        {left > 0 && ` ${count(left, "file was", "files were")} left out. You can see why under Already added.`}
        {live > 0 && ` ${count(live, "Live Photo counts", "Live Photos count")} as one each, though ${live === 1 ? "it has" : "they have"} two files.`}
      </p>
      <ButtonLink kind="primary" href={`/trips/${tripId}/sort`}>
        Start sorting
      </ButtonLink>
    </div>
  );
}
