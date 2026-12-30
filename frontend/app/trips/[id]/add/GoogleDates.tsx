"use client";

import { useEffect, useState } from "react";
import { Dialog } from "@/components/Dialog";
import { ErrorNote } from "@/components/States";
import { Button } from "@/components/ui";
import { api, type ApiError, type Downloads } from "@/lib/api";
import { arrival, count, formatSize, shortDay } from "@/lib/format";
import { searchPage, searchText } from "@/lib/googleSearch";
import type { Import } from "./start";
import styles from "./add.module.css";

const POLL = 3000;

type Props = { trip: number; busy: boolean; /** Starts an import, and leaves this open. */ add: (source: Import) => Promise<void>; onZip: () => void; onClose: () => void };

/** Google lets nobody read a library, but its website finds photos by day or by words and downloads what's selected. This opens it there and looks for the zip. */
export function GoogleDates({ trip, busy, add, onZip, onClose }: Props) {
  const [now, setNow] = useState<Downloads>();
  const [error, setError] = useState<ApiError>();
  const [attempt, setAttempt] = useState(0);
  const [words, setWords] = useState("");
  // Until the owner changes them, they're the days the trip has so far.
  const [from, setFrom] = useState<string>();
  const [to, setTo] = useState<string>();
  const [opened, setOpened] = useState(false);

  useEffect(() => {
    let current = true;
    let timer: ReturnType<typeof setTimeout>;
    const look = () =>
      api<Downloads>(`trips/${trip}/downloads`).then(
        (found) => {
          if (!current) return;
          setNow(found);
          timer = setTimeout(look, POLL);
        },
        (e) => current && setError(e),
      );
    void look();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [trip, attempt]);

  const first = from ?? now?.days[0] ?? "";
  const last = to ?? now?.days[1] ?? "";
  const text = searchText(words, first, last);
  const label = words.trim() || (first && last ? (first === last ? shortDay(first) : `${shortDay(first)} to ${shortDay(last)}`) : "");
  const found = now?.found ?? [];
  return (
    <Dialog title="Find them in Google Photos" onClose={onClose}>
      <div className={styles.days}>
        <label className="field">
          From
          <input className="input" type="date" value={first} max="9999-12-31" onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label className="field">
          To
          <input className="input" type="date" value={last} max="9999-12-31" onChange={(e) => setTo(e.target.value)} />
        </label>
      </div>
      <label className="field">
        Search, if you like
        <input className="input" type="text" value={words} maxLength={200} placeholder="A place, a person or a thing" autoComplete="off" onChange={(e) => setWords(e.target.value)} />
      </label>
      <a className={found.length ? "button" : "button primary"} href={searchPage(text)} target="_blank" rel="noreferrer" onClick={() => setOpened(true)}>
        Open Google Photos
      </a>
      {opened && !found.length && (
        <>
          <ol className={styles.steps}>
            <li>Select the first photo, then hold Shift and click the last one. Up to 500 at a time.</li>
            <li>Press Shift and D to download them.</li>
            <li>Come back here. What was downloaded shows below.</li>
          </ol>
          {text && (
            <p className="muted small">
              If Google shows something else, paste this in its search bar: <span className={styles.address}>{text}</span>
            </p>
          )}
        </>
      )}
      {error ? (
        <ErrorNote
          error={error}
          retry={() => {
            setError(undefined);
            setAttempt(attempt + 1);
          }}
        />
      ) : (
        found.length > 0 && (
          <ul className={`rows ${styles.wide}`} aria-label="Downloaded from Google Photos">
            {found.map((d) => (
              <li key={`${d.path} ${d.at}`}>
                <span className={styles.path}>
                  {count(d.count, "file")}, {formatSize(d.size)}
                  <br />
                  <span className="muted small">
                    {d.name}, {arrival(d.at)}
                  </span>
                </span>
                <Button
                  kind="primary"
                  disabled={busy}
                  aria-label={`Add ${count(d.count, "file")} from ${d.name}`}
                  onClick={() =>
                    void add({ kind: "takeout", location: d.path, label: `Google Photos${label && `, ${label}`}` }).then(() => {
                      if (found.length === 1) onClose();
                      else setNow((n) => n && { ...n, found: n.found.filter((o) => o.path !== d.path) });
                    })
                  }
                >
                  Add
                </Button>
              </li>
            ))}
          </ul>
        )
      )}
      <p role="status" className="muted small">
        {!error && opened && !found.length && now && `Waiting for the download in ${now.folder}. Keep this page open.`}
        {found.length > 0 && "Compare the number with how many you selected. A Live Photo can be two files."}
      </p>
      <div className="dialog-actions">
        <Button onClick={onZip} disabled={busy}>
          Choose a zip
        </Button>
        <Button data-autofocus onClick={onClose}>
          Close
        </Button>
      </div>
    </Dialog>
  );
}
