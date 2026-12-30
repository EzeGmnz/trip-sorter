"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useSession } from "@/components/App";
import { Dialog } from "@/components/Dialog";
import { NextIcon } from "@/components/Icons";
import { JobProgress } from "@/components/JobProgress";
import { Page } from "@/components/Page";
import { howMany, Problems } from "@/components/Problems";
import { ErrorNote, Loading } from "@/components/States";
import { Button, ButtonLink, Message, NextLink } from "@/components/ui";
import { api, type AirDrop, type JobResult, type Place, type SourceKind } from "@/lib/api";
import { landSoon } from "@/lib/focus";
import { count, number } from "@/lib/format";
import { isActive, useAction, useLoadWhenVisible, useStore, useTrip, useTripId } from "@/lib/hooks";
import { FULLER, lostLines } from "@/lib/lost";
import { Store } from "@/lib/store";
import { Cable } from "./Cable";
import { ChooseFolder, SetUp, type Cloud } from "./Cloud";
import { Deliveries, FromPhone } from "./FromPhone";
import { GoogleDates } from "./GoogleDates";
import { GoogleDrive } from "./GoogleDrive";
import { FromGoogle, GooglePicker } from "./GooglePicker";
import { Row } from "./Row";
import type { Import } from "./start";
import styles from "./add.module.css";

const KIND: Record<SourceKind, string> = { folder: "Folder", card: "Card", camera: "Cable", takeout: "Google download", google: "Google Photos", dropbox: "Dropbox", drive: "Google Drive", phone: "Wi-Fi", airdrop: "AirDrop" };

/** What went wrong with a sign-in, by the word the Mac adds to the address on the way back. */
const PROBLEM: Record<string, string> = {
  cancelled: "The sign-in was cancelled.",
  permissions: "Trip Sorter needs to be allowed to read files. In its settings at Dropbox, turn on files.metadata.read and files.content.read, then connect again.",
  failed: "The sign-in didn't work. Try again, and check the app key if it keeps happening.",
};
const GOOGLE_PROBLEM: Record<string, string> = {
  cancelled: PROBLEM.cancelled,
  permissions: "Trip Sorter needs to be allowed to see the photos you choose. Sign in again and leave that permission on.",
  failed: "The sign-in didn't work. Try again, and check that you use the Google account that made the project.",
};
const DRIVE_PROBLEM: Record<string, string> = { ...GOOGLE_PROBLEM, permissions: "Trip Sorter needs to be allowed to see your files in Google Drive. Sign in again and leave that permission on." };

const POLL = 2000;
const PATIENCE = 5 * 60000;

const places = new Store(() => api<{ sources: Place[] }>("sources"));

/** `both` is the choice between the ways to get photos from Google, and `dates` the one on its website. */
type Open = "phone" | "cable" | "both" | "dates" | SourceKind;

export default function AddPage() {
  const id = useTripId();
  const { owner } = useSession();
  const { trip, error, reload } = useTrip(id);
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
  return (
    <Page title="Add photos" back={back} color={trip.color}>
      <Add trip={trip} reload={reload} />
    </Page>
  );
}

function Add({ trip, reload }: { trip: NonNullable<ReturnType<typeof useTrip>["trip"]>; reload: () => Promise<void> }) {
  const { id } = trip;
  const { busy, run } = useAction();
  const { data, error } = useStore(places);
  const params = useSearchParams();
  // Where a sign-in just came back from, and how it went.
  const [came, setCame] = useState(() => ({ from: params.get("connected"), problem: params.get("problem") }));
  const [open, setOpen] = useState<Open | undefined>(() => (came.from && !came.problem && (came.from === "google" || !trip.sources.some((s) => s.kind === came.from)) ? (came.from as SourceKind) : undefined));
  const [airdrop, setAirdrop] = useState<AirDrop>();
  const [choosing, setChoosing] = useState(false);
  const [folder, setFolder] = useState<string>();
  const [signing, setSigning] = useState<{ kind: SourceKind; until: number }>();
  const [onPhone] = useState(() => /iPhone|iPad|Android/.test(navigator.userAgent));
  useLoadWhenVisible(places.refresh);

  useEffect(() => {
    // Shown once, so loading the page again doesn't open it again.
    if (window.location.search) window.history.replaceState(null, "", window.location.pathname);
  }, []);

  const here = new Map(data?.sources.map((p) => [p.kind, p]));
  const nearby = here.has("airdrop");
  const jobs = trip.jobs.length ? trip.jobs[0].id : 0;
  useEffect(() => {
    // Looks again after each import, because what was added isn't new anymore.
    if (nearby) void api<AirDrop>(`trips/${id}/airdrop`).then(setAirdrop, () => {});
  }, [id, nearby, jobs]);

  const start = (source: Import) =>
    void run(async () => {
      setOpen(undefined);
      setCame({ from: null, problem: null });
      await api(`trips/${id}/import`, source);
      await reload();
    });

  /** Starts one and leaves the dialog open, because there may be more to add. */
  const add = (source: Import) =>
    run(async () => {
      await api(`trips/${id}/import`, source);
      await reload();
    });

  /** Opens the Mac's own window and waits for a choice. */
  async function choose(zip: boolean, then: (path: string) => void) {
    setOpen(undefined);
    setChoosing(true);
    await run(async () => {
      const { path } = await api<{ path: string }>("choose", { zip });
      if (path) then(path);
    });
    setChoosing(false);
  }

  const accounts = (data?.sources ?? []).filter((p): p is Cloud => !!p.account);
  const connected = (kind: SourceKind) => accounts.find((c) => c.kind === kind)?.account.connected;
  // It has no folders, so it has a page of its own.
  const google = accounts.find((c) => c.kind === "google");
  const clouds = accounts.filter((c) => c !== google);
  const cloud = clouds.find((c) => c.kind === open);
  const connect = (kind: SourceKind) =>
    void run(async () => {
      const { page } = await api<{ page?: string }>(`sources/${kind}`, { action: "connect", trip: id, from: window.location.origin });
      // Away to the service and straight back here. From a phone it opens on the Mac instead, because the service can't find the phone.
      if (page) window.location.assign(page);
      else setSigning({ kind, until: Date.now() + PATIENCE });
    });
  /** The file that Google offers for download, which is for everything of Google's. */
  const setUp = (kind: SourceKind) =>
    run(async () => {
      await api(`sources/${kind}`, { action: "setup" });
      await places.load();
    });
  const disconnect = (kind: SourceKind) =>
    void run(async () => {
      await api(`sources/${kind}`, { action: "disconnect" });
      setSigning(undefined);
      setOpen(undefined);
      await places.load();
    });

  const until = signing?.until ?? 0;
  const waiting = !!signing && !connected(signing.kind);
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => (Date.now() > until ? setSigning(undefined) : document.hidden || void places.load()), POLL);
    return () => clearInterval(timer);
  }, [waiting, until]);

  const running = trip.jobs.some((j) => isActive(j) && (j.kind === "import" || j.kind === "analyze"));
  // One that was stopped tells about itself, next to its progress.
  const last = trip.jobs.find((j) => j.kind === "import" && (j.state === "done" || j.state === "stopped"));
  const live = trip.jobs.find((j) => j.kind === "analyze" && j.state === "done")?.result.live ?? 0;
  const blocked = busy || choosing;
  // Choosing closes the dialog, and nothing below can be pressed until the import has started.
  const ask = useRef<HTMLHeadingElement>(null);
  useEffect(() => landSoon(() => ask.current), [open, folder, blocked]);

  return (
    <>
      <JobProgress jobs={trip.jobs} kinds={["import", "analyze"]} />
      {running && trip.ready > 0 && (
        <div className={styles.early}>
          <NextLink href={`/trips/${id}/sort`} left={`${number(trip.ready)} ready`}>
            Start sorting
          </NextLink>
          <p className="muted small">The rest join while you sort.</p>
        </div>
      )}
      {!running && last?.state === "done" && <Result result={last.result} live={live} tripId={id} />}
      {choosing && (
        <p role="status" className={styles.note}>
          A window opened on your Mac. Choose there to continue.
        </p>
      )}
      {waiting && !open && (
        <p role="status" className={styles.note}>
          Finish signing in on your Mac, in the browser window that opened.
        </p>
      )}
      {came.problem && (
        <p role="alert" className={styles.note}>
          {(came.from === "google" ? GOOGLE_PROBLEM : came.from === "drive" ? DRIVE_PROBLEM : PROBLEM)[came.problem] ?? PROBLEM.failed}
        </p>
      )}
      {airdrop && airdrop.deliveries.length > 0 && !open && (
        <div className={styles.note}>
          <Deliveries found={airdrop} busy={blocked} start={start} />
        </div>
      )}

      <h2 ref={ask} className={styles.ask}>Where are the photos?</h2>
      {!data && (error ? <ErrorNote error={error} retry={places.load} /> : <Loading label="Loading" />)}
      {data && (
        <ul className={`list ${styles.places}`}>
          {onPhone && (
            <li>
              <Link className={styles.row} href={`/send?trip=${id}`} prefetch={false}>
                <span>
                  <strong>On this phone</strong>
                  <span className="muted small">Choose photos and videos to send</span>
                </span>
                <NextIcon />
              </Link>
            </li>
          )}
          <Row title={onPhone ? "On another phone" : "On a phone"} onClick={() => setOpen("phone")} disabled={blocked}>
            {nearby ? "Over Wi-Fi, with AirDrop or with a cable" : "Sent from its browser"}
          </Row>
          {here.has("card") && (
            <Row title="On a camera or card" onClick={() => setOpen("cable")} disabled={blocked}>
              Plug it into the Mac
            </Row>
          )}
          {clouds.map((c) => (
            <Row key={c.kind} title={`In ${c.name}`} onClick={() => (c.account.connected || !c.account.configured || c.kind === "drive" ? setOpen(c.kind) : connect(c.kind))} disabled={blocked}>
              {c.account.connected ? "Choose a folder" : c.account.configured ? "Sign in, then choose a folder" : "Set it up once, then choose a folder"}
            </Row>
          ))}
          <Row title="In a folder on this Mac" onClick={() => void choose(false, setFolder)} disabled={blocked}>
            Copy them, or use them where they are
          </Row>
          <Row title="In Google Photos" onClick={() => setOpen(google ? "both" : "takeout")} disabled={blocked}>
            {google ? "By date or search, or choose some" : "Download them from Google first"}
          </Row>
        </ul>
      )}

      {trip.sources.length > 0 && (
        <section className={styles.added}>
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
                {s.again && (connected(s.kind) ?? true) && (
                  <Button disabled={blocked || running} onClick={() => start({ again: s.id })} aria-label={`Import from ${s.label} again`}>
                    Import again
                  </Button>
                )}
                {s.problems.length > 0 && <Problems problems={s.problems} />}
              </li>
            ))}
          </ul>
        </section>
      )}

      {open === "phone" && <FromPhone trip={id} airdrop={airdrop} setAirdrop={setAirdrop} busy={blocked} start={start} onClose={() => setOpen(undefined)} nearby={nearby} />}
      {open === "cable" && (
        <Dialog title="From a camera or card" onClose={() => setOpen(undefined)}>
          <Cable busy={blocked} start={start} />
          <div className="dialog-actions">
            <Button data-autofocus onClick={() => setOpen(undefined)}>
              Cancel
            </Button>
          </div>
        </Dialog>
      )}
      {open === "takeout" && (
        <Dialog title="From Google Photos" onClose={() => setOpen(undefined)}>
          <p>
            Google doesn&apos;t let apps browse your library. To bring in everything, or a whole album, download it from{" "}
            <a href="https://takeout.google.com" target="_blank" rel="noreferrer">
              takeout.google.com
            </a>
            , then choose what you downloaded.
          </p>
          <div className="actions">
            <Button kind="primary" onClick={() => void choose(true, (path) => start({ kind: "takeout", location: path }))} disabled={blocked}>
              Choose a zip
            </Button>
            <Button onClick={() => void choose(false, (path) => start({ kind: "takeout", location: path }))} disabled={blocked}>
              Choose a folder of zips
            </Button>
          </div>
          <div className="dialog-actions">
            <Button data-autofocus onClick={() => setOpen(undefined)}>
              Cancel
            </Button>
          </div>
        </Dialog>
      )}
      {cloud?.kind === "drive" && !cloud.account.connected && (
        <GoogleDrive cloud={cloud} busy={blocked} waiting={waiting} onConnect={() => connect("drive")} onSetUp={() => setUp("drive")} onClose={() => setOpen(undefined)} />
      )}
      {cloud && cloud.kind !== "drive" && !cloud.account.configured && (
        <SetUp
          cloud={cloud}
          onClose={() => setOpen(undefined)}
          onDone={() => {
            setOpen(undefined);
            void places.load();
            connect(cloud.kind);
          }}
        />
      )}
      {cloud?.account.connected && (
        <ChooseFolder
          cloud={cloud}
          busy={blocked}
          start={start}
          onClose={() => setOpen(undefined)}
          onDisconnect={() => disconnect(cloud.kind)}
        />
      )}
      {open === "both" && <FromGoogle busy={blocked} onDates={nearby && !onPhone ? () => setOpen("dates") : undefined} onPick={() => setOpen("google")} onTakeout={() => setOpen("takeout")} onClose={() => setOpen(undefined)} />}
      {open === "dates" && <GoogleDates trip={id} busy={blocked} add={add} onZip={() => void choose(true, (path) => start({ kind: "takeout", location: path }))} onClose={() => setOpen(undefined)} />}
      {open === "google" && google && (
        <GooglePicker
          cloud={google}
          trip={id}
          busy={blocked}
          waiting={waiting}
          onPhone={onPhone}
          start={start}
          onConnect={() => connect("google")}
          onSetUp={() => setUp("google")}
          onDisconnect={() => disconnect("google")}
          onClose={() => setOpen(undefined)}
        />
      )}
      {folder && (
        <Dialog title="How should this trip use the folder?" onClose={() => setFolder(undefined)}>
          <p className={`muted small ${styles.path}`}>{folder}</p>
          <div className={`list ${styles.folders}`}>
            {[
              { managed: true, title: "Copy into this trip", text: "Makes a checked copy in the trip's folder. Needs space on the Mac." },
              { managed: false, title: "Use where they are", text: "Takes no extra space. The files stay where they are. If they're on this Mac, you can later choose to move rejected ones to the Trash." },
            ].map((way) => (
              <button
                key={way.title}
                className={styles.option}
                disabled={busy}
                onClick={() => {
                  setFolder(undefined);
                  start({ kind: "folder", location: folder, managed: way.managed });
                }}
              >
                <strong>{way.title}</strong>
                <span className="muted small">{way.text}</span>
              </button>
            ))}
          </div>
          <div className="dialog-actions">
            <Button onClick={() => setFolder(undefined)}>Cancel</Button>
          </div>
        </Dialog>
      )}
    </>
  );
}

function Result({ result, live, tripId }: { result: JobResult; live: number; tripId: number }) {
  const lines = lostLines(result.lost ?? {});
  const left = howMany(result.problems?.filter((p) => p.left));
  const failed = howMany(result.problems) - left;
  return (
    <div className={styles.result}>
      <div className={styles.said} role="status">
        <p>
          {result.added ? `Added ${count(result.added, "item")}.` : result.empty ? "Nothing could be seen on it. On an Android phone, tap the USB notification, choose PTP or Transfer photos, then try again." : "Nothing new to add."}
          {!!result.restored && ` ${count(result.restored, "photo")} of this trip had gone missing on this Mac and ${result.restored === 1 ? "is" : "are"} back.`}
          {!!result.attached && ` ${count(result.attached, "file was", "files were")} added next to the photo ${result.attached === 1 ? "it belongs" : "they belong"} to.`}
          {!!result.rejected_before && ` ${count(result.rejected_before, "reject")} you moved to the Trash before ${result.rejected_before === 1 ? "wasn't" : "weren't"} added again.`}
          {!!result.on_drive && ` ${count(result.on_drive.count, "photo is", "photos are")} only on ${result.on_drive.name} now, so ${result.on_drive.count === 1 ? "it stays" : "they stay"} there. You can bring ${result.on_drive.count === 1 ? "it" : "them"} back on the Finish page.`}
          {!!result.duplicates && ` Left out ${count(result.duplicates, "exact copy", "exact copies")}.`}
          {failed > 0 && ` ${count(failed, "file")} had a problem.`}
          {left > 0 && ` ${count(left, "file was", "files were")} left out. You can see why under Already added.`}
          {live > 0 && ` ${count(live, "Live Photo counts", "Live Photos count")} as one each, though ${live === 1 ? "it has" : "they have"} two files.`}
        </p>
        <ButtonLink kind="primary" href={`/trips/${tripId}/sort`}>
          Start sorting
        </ButtonLink>
      </div>
      {result.icloud && (
        <Message>
          <p>This iPhone uses iCloud Photos, so some originals may be only in iCloud. A cable can&apos;t get those. Use AirDrop for them, or choose Download and Keep Originals in the iPhone&apos;s iCloud settings first.</p>
        </Message>
      )}
      {result.google && (
        <Message>
          {result.google.alike > 0 && (
            <p>
              {count(result.google.alike, "photo looks", "photos look")} like {result.google.alike === 1 ? "one" : "ones"} this trip already has. Google&apos;s copy is another file, so both are here. The one you had is the better one to keep, and Similar shows them together.
            </p>
          )}
          {result.google.still > 0 && <p>{count(result.google.still, "Live Photo")} came without {result.google.still === 1 ? "its" : "their"} video. Takeout has {result.google.still === 1 ? "it" : "them"}.</p>}
        </Message>
      )}
      {lines.length > 0 && (
        <Message>
          <ul className="stack">
            {lines.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <p className="muted small">{FULLER}</p>
        </Message>
      )}
    </div>
  );
}
