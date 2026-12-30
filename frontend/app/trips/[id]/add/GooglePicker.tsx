"use client";

import { useEffect, useRef, useState } from "react";
import { Dialog } from "@/components/Dialog";
import { ErrorNote, Loading } from "@/components/States";
import { Button } from "@/components/ui";
import { api, type ApiError, type Picking } from "@/lib/api";
import { shortDay } from "@/lib/format";
import type { Cloud } from "./Cloud";
import type { Start } from "./start";
import styles from "./add.module.css";

export const Away = ({ href, children }: { href: string; children: string }) => (
  <a href={href} target="_blank" rel="noreferrer">
    {children}
  </a>
);

const APIS = { photospicker: "Google Photos Picker API", drive: "Google Drive API" };

export const TurnOn = ({ api }: { api: keyof typeof APIS }) => (
  <>
    For the same project, turn on the <Away href={`https://console.cloud.google.com/apis/library/${api}.googleapis.com`}>{APIS[api]}</Away>
  </>
);

/** Making a project at Google, which its owner does once for everything of Google's. */
export const GoogleSteps = ({ api, has, choosing }: { api: keyof typeof APIS; /** What's in the account to use. */ has: string; choosing: boolean }) => (
  <>
    <p>Set this up once, in about 5 minutes.</p>
    <ol className={styles.steps}>
      <li>
        Open <Away href="https://console.cloud.google.com/auth/overview/personal">Google&apos;s setup for personal use</Away>, signed in to the Google account that has {has}
      </li>
      <li>Choose &ldquo;Desktop app&rdquo;, continue, then choose &ldquo;Download JSON&rdquo;</li>
      <li>
        <TurnOn api={api} />
      </li>
      <li>Come back here and choose that file</li>
    </ol>
    {choosing && (
      <p role="status" className="muted small">
        A window opened on your Mac. Choose the file there to continue.
      </p>
    )}
  </>
);

/** Which of the ways to get photos out of Google Photos. */
export const FromGoogle = ({ busy, onDates, onPick, onTakeout, onClose }: { busy: boolean; /** Only on the computer that runs the app, where the download ends up. */ onDates?: () => void; onPick: () => void; onTakeout: () => void; onClose: () => void }) => (
  <Dialog title="From Google Photos" onClose={onClose}>
    <div className={`list ${styles.folders}`}>
      {onDates && (
        <button className={styles.option} disabled={busy} onClick={onDates}>
          <strong>Find them by date or search</strong>
          <span className="muted small">Opens Google Photos at the days of the trip. You download them there, and they come in from this Mac.</span>
        </button>
      )}
      <button className={styles.option} disabled={busy} onClick={onPick}>
        <strong>Choose some photos</strong>
        <span className="muted small">Quick, for up to 2,000 at a time. They come without the place where they were taken, and videos aren&apos;t the originals.</span>
      </button>
      <button className={styles.option} disabled={busy} onClick={onTakeout}>
        <strong>Download with Takeout</strong>
        <span className="muted small">Everything, with places and original videos. Google needs a while to get it ready.</span>
      </button>
    </div>
    <div className="dialog-actions">
      <Button data-autofocus onClick={onClose}>
        Cancel
      </Button>
    </div>
  </Dialog>
);

type Props = {
  cloud: Cloud;
  trip: number;
  busy: boolean;
  /** Someone is signing in on the Mac. */ waiting: boolean;
  onPhone: boolean;
  start: Start;
  onConnect: () => void;
  onSetUp: () => Promise<void>;
  onDisconnect: () => void;
  onClose: () => void;
};

/** Choosing in Google's own window: setting it up once, signing in, and waiting until the owner is done there. */
export function GooglePicker({ cloud, trip, busy, waiting, onPhone, start, onConnect, onSetUp, onDisconnect, onClose }: Props) {
  const { configured, connected } = cloud.account;
  const [choosing, setChoosing] = useState(false);
  return (
    <Dialog title="Choose in Google Photos" onClose={onClose}>
      <p>Photos come without the place where they were taken, and videos are converted copies, not the originals. Takeout has everything.</p>
      {!configured && <GoogleSteps api="photospicker" has="your photos" choosing={choosing} />}
      {configured && !connected && (
        <>
          <p>
            If you only used Google for uploading so far, one step is missing. <TurnOn api="photospicker" />.
          </p>
          <p>Then sign in. Trip Sorter can only see what you choose, and uploading stays as it is.</p>
          {waiting && <p role="status">Finish signing in on your Mac, in the browser window that opened.</p>}
        </>
      )}
      {connected && <Choosing trip={trip} onPhone={onPhone} start={start} />}
      {connected && (
        <p className={styles.account}>
          <span className="muted small">Signed in to Google. Nothing there is ever changed or deleted.</span>
          <Button kind="text" className="small" onClick={onDisconnect} disabled={busy}>
            Disconnect
          </Button>
        </p>
      )}
      <div className="dialog-actions">
        <Button data-autofocus onClick={onClose}>
          Cancel
        </Button>
        {!configured && (
          <Button
            kind="primary"
            disabled={busy || choosing}
            onClick={() => {
              setChoosing(true);
              void onSetUp().finally(() => setChoosing(false));
            }}
          >
            Choose the file
          </Button>
        )}
        {configured && !connected && (
          <Button kind="primary" onClick={onConnect} disabled={busy || waiting}>
            Sign in to Google
          </Button>
        )}
      </div>
    </Dialog>
  );
}

/** Google's window is on another tab or in its app, so this one keeps asking even while nobody sees it. */
function Choosing({ trip, onPhone, start }: { trip: number; onPhone: boolean; start: Start }) {
  const [now, setNow] = useState<Picking>();
  const [error, setError] = useState<ApiError>();
  const [opened, setOpened] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const begin = useRef(start);
  useEffect(() => {
    begin.current = start;
  });
  useEffect(() => {
    let current = true;
    let timer: ReturnType<typeof setTimeout>;
    let misses = 0;
    const heard = (picking: Picking) => {
      if (!current) return;
      misses = 0;
      setNow(picking);
      if ("over" in picking) return;
      if (picking.picked) begin.current({ kind: "google", location: picking.session, label: `Chosen ${shortDay(new Date().toLocaleDateString("sv"))}` });
      else wait(picking.every);
    };
    const wait = (seconds: number) => {
      timer = setTimeout(() => {
        api<Picking>(`trips/${trip}/picker`).then(heard, (e) => {
          // A phone loses its connection for a moment when it comes back from another app.
          if (current && ++misses < 3) wait(seconds);
          else if (current) setError(e);
        });
      }, seconds * 1000);
    };
    api<Picking>(`trips/${trip}/picker`, {}).then(heard, (e) => current && setError(e));
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [trip, attempt]);

  const again = () => {
    setError(undefined);
    setNow(undefined);
    setOpened(false);
    setAttempt(attempt + 1);
  };
  if (error)
    return (
      <>
        <ErrorNote error={error} retry={again} />
        {error.message.includes("Picker API") && (
          <p>
            <TurnOn api="photospicker" />.
          </p>
        )}
      </>
    );
  if (!now) return <Loading label="Asking Google for a page" />;
  if ("over" in now)
    return (
      <div className="state" role="status">
        <p>Google stopped waiting for you to choose.</p>
        <Button onClick={again}>Start again</Button>
      </div>
    );
  if (now.picked) return <Loading label="Starting the import" />;
  return (
    <>
      <p>
        Open Google Photos, choose, and press Done there. The photos then come in here by themselves. {onPhone ? "This phone has to be signed in to the same Google account as the Mac." : "You can search for a place, a date or the name of an album."}
      </p>
      {/* Google closes its tab by itself if asked, but its app on a phone needs the page that says it's done. */}
      <a className="button primary" href={onPhone ? now.page : `${now.page}/autoclose`} target="_blank" rel="noreferrer" onClick={() => setOpened(true)}>
        Open Google Photos
      </a>
      <p role="status" className="muted small">
        {opened && "Waiting until you press Done in Google Photos. Keep this page open."}
      </p>
    </>
  );
}
