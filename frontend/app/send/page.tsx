"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Problems } from "@/components/Problems";
import { Loading } from "@/components/States";
import { Button, Message } from "@/components/ui";
import { messageOf } from "@/lib/api";
import { count, number } from "@/lib/format";
import { useTitle } from "@/lib/hooks";
import { FULLER, lostLines } from "@/lib/lost";
import { connect, Sender, type Progress } from "@/lib/send";
import styles from "./send.module.css";

type Opened = { trip: string; id: number; sender: Sender };

const unfinished = (trip: number) => `trip-sorter:sending:${trip}`;

/** Opened by scanning a code on the Mac. A phone sends photos and videos from here without being signed in. */
export default function SendPage() {
  const [opened, setOpened] = useState<Opened>();
  useTitle("Send photos");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const id = Number(new URLSearchParams(window.location.search).get("trip"));
    const link = connect(id, window.location.hash.slice(1));
    let current = true;
    link.offer([]).then(
      ({ trip, piece }) => current && setOpened({ trip, id, sender: new Sender(link, piece) }),
      (e) => current && setError(messageOf(e)),
    );
    return () => {
      current = false;
    };
  }, [attempt]);

  if (!opened)
    return error ? (
      <div className="state" role="alert">
        <p>{error}</p>
        <Button
          onClick={() => {
            setError("");
            setAttempt(attempt + 1);
          }}
        >
          Try again
        </Button>
      </div>
    ) : (
      <Loading label="Connecting to the Mac" />
    );
  return <Send {...opened} />;
}

function Send({ trip, id, sender }: Opened) {
  const progress = useSyncExternalStore(sender.subscribe, sender.state, sender.state);
  const input = useRef<HTMLInputElement>(null);
  const [left] = useState(() => localStorage.getItem(unfinished(id)));
  const sending = progress.files > 0 && !progress.finished && !progress.refused;

  useEffect(() => {
    const back = () => {
      if (!document.hidden) sender.wake();
    };
    document.addEventListener("visibilitychange", back);
    window.addEventListener("online", back);
    window.addEventListener("pageshow", back);
    return () => {
      document.removeEventListener("visibilitychange", back);
      window.removeEventListener("online", back);
      window.removeEventListener("pageshow", back);
    };
  }, [sender]);

  useEffect(() => {
    // Files can't be kept once the page is closed, but knowing that some were left can.
    if (sending || progress.gone) localStorage.setItem(unfinished(id), "1");
    else if (progress.finished) localStorage.removeItem(unfinished(id));
  }, [id, sending, progress.gone, progress.finished]);

  useEffect(() => {
    if (!sending) return;
    // Only possible over HTTPS, so not on the same Wi-Fi. There, a locked screen makes it wait.
    let lock: WakeLockSentinel | undefined;
    const keep = () => {
      if (!document.hidden) void navigator.wakeLock?.request("screen").then((l) => (lock = l), () => {});
    };
    keep();
    document.addEventListener("visibilitychange", keep);
    return () => {
      document.removeEventListener("visibilitychange", keep);
      void lock?.release();
    };
  }, [sending]);

  return (
    <main className={styles.send}>
      <h1>Send photos</h1>
      <p className="muted">To {trip}, on the Mac</p>
      <Status progress={progress} left={!!left} />
      <input
        ref={input}
        className="visually-hidden"
        type="file"
        accept="image/*,video/*"
        multiple
        tabIndex={-1}
        aria-label="Photos and videos"
        onChange={(e) => {
          const files = [...(e.target.files ?? [])];
          e.target.value = "";
          if (files.length) sender.add(files);
        }}
      />
      {!progress.refused && (
        <Button kind={sending ? "plain" : "primary"} big onClick={() => input.current?.click()}>
          {progress.files ? "Choose more" : "Choose photos and videos"}
        </Button>
      )}
      {!progress.files && <Before />}
    </main>
  );
}

function Status({ progress: p, left }: { progress: Progress; left: boolean }) {
  const lines = lostLines(p.lost);
  if (!p.files) return left && <Message>Some photos weren&apos;t sent last time. Choose the same ones again: what arrived isn&apos;t sent twice.</Message>;
  return (
    <>
      <div className={styles.progress} role="status">
        {p.finished || p.refused ? (
          <p>
            <strong>
              {p.added > 0 && `${count(p.added, "item")} added to the trip. `}
              {p.there > 0 && `${number(p.there)} ${p.there === 1 ? "was" : "were"} already there. `}
              {!p.added && !p.there && "Nothing was added."}
            </strong>
          </p>
        ) : (
          <>
            <p className={styles.numbers}>
              <span>{p.paused ? "Stopped on the Mac" : p.arrived < p.files ? "Sending" : "Adding to the trip"}</span>
              <span className="muted">
                {number(p.arrived)} of {number(p.files)}
              </span>
            </p>
            <progress aria-label="Sent" max={p.bytes || 1} value={p.done} />
            <p className="muted small">{p.paused ? "What you sent is kept there. To carry on, press Import again on the Mac's Add photos page, or scan a new code there." : p.stuck ? "Can't reach the Mac. It goes on by itself when both are on the same Wi-Fi." : "Keep this page open. If the screen locks, it waits and goes on when you come back."}</p>
          </>
        )}
      </div>
      {p.refused && <Message role="alert">{p.refused}</Message>}
      {p.gone > 0 && <Message role="alert">The phone closed {count(p.gone, "file")} before {p.gone === 1 ? "it was" : "they were"} sent. Choose the same ones again: what arrived isn&apos;t sent twice.</Message>}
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
      {!p.refused && p.problems.length > 0 && <Problems problems={p.problems} />}
    </>
  );
}

/** What to know before choosing, for the phone it's opened on. */
function Before() {
  const [agent] = useState(() => navigator.userAgent);
  if (/iPhone|iPad/.test(agent))
    return (
      <section className={styles.before}>
        <h2>To send originals</h2>
        <ol>
          <li>When your photos show, tap the options button at the bottom</li>
          <li>Under Format, choose Current</li>
          <li>Keep Include Location on</li>
        </ol>
        <p className="muted small">The iPhone remembers this. Live Photos arrive without their video. To keep it, use AirDrop or a cable.</p>
      </section>
    );
  if (/Android/.test(agent)) return <p className="muted small">Android leaves out where photos were taken when a browser sends them. To keep that, use a cable.</p>;
  return null;
}
