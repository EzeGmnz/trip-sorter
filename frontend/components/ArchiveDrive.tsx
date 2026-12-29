"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, type Archive, type ArchiveDrive as Drive, type Archives, type Problem, type Trip } from "@/lib/api";
import { arrival, count, formatSize, inWords, number } from "@/lib/format";
import { isActive, useAction, useLoadWhenVisible, useReloadAfterJobs, useStore } from "@/lib/hooks";
import { Store } from "@/lib/store";
import { FreeMac, OnlyThere } from "./ArchiveAway";
import { JobProgress } from "./JobProgress";
import { Files, howMany, Problems } from "./Problems";
import { ErrorNote, Loading } from "./States";
import { Stop } from "./Stop";
import { Button, Message, Segmented } from "./ui";
import styles from "./ArchiveDrive.module.css";

/** How often to look for a drive that was just plugged in. */
const LOOK = 5000;

const stores = new Map<number, Store<Archives>>();
const storeOf = (trip: number) => {
  if (!stores.has(trip)) stores.set(trip, new Store(() => api<Archives>(`trips/${trip}/archive`)));
  return stores.get(trip)!;
};

type What = "originals" | "album";
const WHAT: { value: What; label: string }[] = [
  { value: "originals", label: "Album and originals" },
  { value: "album", label: "Album only" },
];

/** Copies a finished trip to an external drive, says where it is, and checks it there. `changed` means the folders are out of date. */
export function ArchiveDrive({ trip, changed, reload }: { trip: Trip; changed: boolean; reload: () => Promise<void> }) {
  const store = storeOf(trip.id);
  const { data, error } = useStore(store);
  const { busy, run } = useAction();
  const [what, setWhat] = useState<What>("originals");
  const [picked, setPicked] = useState<{ drive: string; folder?: string }>();
  const active = trip.jobs.some(isActive);
  useLoadWhenVisible(useCallback(() => void store.refresh(), [store]));
  useReloadAfterJobs(trip, () => void store.load());
  useEffect(() => {
    // Nothing tells the page that a drive was plugged in.
    if (active || !trip.finished) return;
    const timer = setInterval(() => !document.hidden && void store.refresh(), LOOK);
    return () => clearInterval(timer);
  }, [store, active, trip.finished]);

  const ask = (body: object) =>
    run(async () => {
      await api(`trips/${trip.id}/archive`, body);
      await reload();
    });
  const usable = data?.drives.filter((d) => !d.why) ?? [];
  const drive = usable.find((d) => d.id === picked?.drive) ?? usable[0];
  // The top of a drive is an empty name, so that counts as picked too.
  const folder = (drive && picked?.drive === drive.id ? picked.folder : undefined) ?? drive?.folder ?? "";

  const pickFolder = () =>
    run(async () => {
      const found = await api<{ drive: string | null; folder: string }>(`trips/${trip.id}/archive`, { action: "folder" });
      if (found.drive) setPicked({ drive: found.drive, folder: found.folder });
      await store.load();
    });

  // When its drive is away, what was there is all that's known.
  const left = (a: Archive) => usable.find((d) => d.id === a.drive)?.left[a.originals ? "originals" : "album"];
  const away = !!data?.archives.some((a) => a.away.files);
  const done = away || (!changed && !!data?.archives.some((a) => a.whole && !a.damage.length && !left(a)));
  const choice = drive && data && (
    <div className={styles.choice}>
      <h3>What to copy</h3>
      <Segmented label="What to copy" options={WHAT} value={what} onChange={setWhat} />
      <Size data={data} drive={drive} what={what} elsewhere={folder !== drive.folder} />
      <p>
        It goes in <strong>{[folder, trip.name].filter(Boolean).join("/")}</strong> on {drive.name}.{" "}
        <button className="text-button" onClick={() => void pickFolder()} disabled={busy || active}>
          Choose another folder
        </button>
      </p>
      <LeftOut {...data.left_out} others={howMany(data.others)} />
      {changed && (
        <Message>
          <p>The folders are out of date, so finish again first if the changes have to be on the drive too.</p>
        </Message>
      )}
      <Button onClick={() => void ask({ action: "start", drive: drive.id, folder, originals: what === "originals" })} disabled={busy || active || !fits(data, drive, what, folder !== drive.folder)}>
        Archive on {drive.name}
      </Button>
    </div>
  );
  const drives = data && (
    <>
      <Drives drives={data.drives} value={drive?.id} onChange={(id) => setPicked({ drive: id })} />
      {choice}
    </>
  );
  return (
    // It's optional, so it only gets the color of the trip once the album is safe in Google Photos.
    <Stop title="Archive on a drive" state={trip.finished && done ? "done" : trip.finished && drive && trip.album_verified ? "now" : "later"}>
      <JobProgress jobs={trip.jobs} kinds={["archive", "archive-check", "remove-check", "remove", "bring-back", "import"]} />
      {!data && trip.finished && (error ? <ErrorNote error={error} retry={store.load} /> : <Loading label="Looking for drives" />)}
      {data?.archives.map((a) => (
        <Kept key={a.id} archive={a} others={data.others} offered={data.offered} busy={busy || active} ask={ask}>
          {/* Not while the folders are out of date, because then part of it was never archived. */}
          {a.connected && a.originals && a.archived_at && !changed && <FreeMac trip={trip} archive={a} onCamera={data.on_camera} reload={reload} />}
        </Kept>
      ))}
      {!trip.finished ? (
        <p className="muted">An external drive can have a copy too, after the folders are made.</p>
      ) : (
        data &&
        (data.cant ? (
          <p className="muted">{data.cant}</p>
        ) : away ? null : done ? (
          <details className={styles.more}>
            <summary>Archive again, or on another drive</summary>
            {drives}
          </details>
        ) : (
          drives
        ))
      )}
    </Stop>
  );
}

const toCopy = (data: Archives, drive: Drive, what: What, elsewhere: boolean) => (elsewhere ? data.sizes[what].bytes : drive.left[what]);
const fits = (data: Archives, drive: Drive, what: What, elsewhere: boolean) => toCopy(data, drive, what, elsewhere) <= drive.free;

/** How much it is, and whether there's room. In a folder that was just picked, everything has to be copied. */
function Size({ data, drive, what, elsewhere }: { data: Archives; drive: Drive; what: What; elsewhere: boolean }) {
  const { files, bytes } = data.sizes[what];
  const left = toCopy(data, drive, what, elsewhere);
  return (
    <>
      <p role="status">
        {count(files, "file")}, {formatSize(bytes)}.{" "}
        {!left ? `${data.others.length ? "All of that is" : "Everything is"} on ${drive.name}.` : left <= drive.free ? `${left < bytes * 0.99 ? `${formatSize(left)} of it isn't on ${drive.name} yet, and that fits.` : `That fits on ${drive.name}.`}` : `It doesn't fit: ${formatSize(left)} has to be copied, and ${drive.name} has ${formatSize(drive.free)} free.`}
      </p>
      {drive.too_big > 0 && (
        <p>
          {count(drive.too_big, "file is", "files are")} too large for the format of {drive.name}, which takes up to 4 GB each, and will be left out. A drive formatted as exFAT or APFS takes any size.
        </p>
      )}
    </>
  );
}

function LeftOut({ unsure = 0, unsorted = 0, later = 0, others }: Archives["left_out"] & { others: number }) {
  const open = [unsure > 0 && `${number(unsure)} marked not sure`, unsorted > 0 && `${number(unsorted)} still to sort`].filter((s) => !!s) as string[];
  return (
    <p className="muted small">
      Rejects aren&apos;t copied.
      {open.length > 0 && ` Neither ${unsure + unsorted === 1 ? "is" : "are"} the ${inWords(open)}.`}
      {later > 0 && ` ${count(later, "photo was", "photos were")} chosen after the trip was finished, so finish again to include ${later === 1 ? "it" : "them"}.`}
      {others > 0 && ` ${count(others, "other file", "other files")} in the trip's folders ${others === 1 ? "isn't" : "aren't"} copied, because the app didn't import or make ${others === 1 ? "it" : "them"}.`}
    </p>
  );
}

function Drives({ drives, value, onChange }: { drives: Drive[]; value?: string; onChange: (id: string) => void }) {
  const not = drives.filter((d) => d.why);
  return (
    <>
      {value === undefined && <p>Connect an external drive to the Mac. It shows up here by itself.</p>}
      {drives.length > 0 && (
        <ul className={`rows ${styles.drives}`} aria-label="Drives">
          {drives
            .filter((d) => !d.why)
            .map((d) => (
              <li key={d.id}>
                <label>
                  <input type="radio" name="drive" checked={d.id === value} onChange={() => onChange(d.id)} />
                  <span>
                    {d.name}
                    <small>{formatSize(d.free)} free</small>
                  </span>
                </label>
              </li>
            ))}
          {not.map((d, i) => (
            <li key={`${d.id}-${i}`}>
              <span className="muted">
                {d.name}
                <small>{d.why}.</small>
              </span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** One place the trip was archived. */
function Kept({ archive: a, others, offered, busy, ask, children }: { archive: Archive; others: Problem[]; offered: Archives["offered"]; busy: boolean; ask: (body: object) => Promise<unknown>; children: ReactNode }) {
  return (
    <div className={styles.archive}>
      <h3>On {a.name}</h3>
      <p>
        {a.archived_at ? `${count(a.files, "file")}${a.originals ? ", with the originals" : ", only the album"}, archived ${arrival(a.archived_at)}.` : `${count(a.files, "file")} so far.`} {a.connected ? "The drive is connected." : "The drive isn't connected now."}
        <br />
        <span className="muted small">{a.folder}</span>
      </p>
      {!a.whole && !a.problems.length && <p role="status">Not everything was copied yet. Archive again to go on.</p>}
      {a.problems.length > 0 && (
        <div role="status">
          <p>{count(a.problems.length, "file")} couldn&apos;t be archived.</p>
          <Problems problems={a.problems} />
        </div>
      )}
      <Files files={others} title={(files) => `Not on the drive: ${files}`} left />
      {a.checked_at && (
        <div role="status">
          <p>
            Checked {arrival(a.checked_at)}. {a.damage.length ? `${count(a.damage.length, "file is", "files are")} missing or different. Archive again to copy what's missing.` : "Every file was as it should be."}
          </p>
          {a.damage.length > 0 && <Problems problems={a.damage} />}
        </div>
      )}
      {a.connected && (
        <div className="actions">
          <Button onClick={() => void ask({ action: "show", archive: a.id })} disabled={busy} aria-label={`Show the archive on ${a.name} in Finder`}>
            Show in Finder
          </Button>
          <Button onClick={() => void ask({ action: "check", archive: a.id })} disabled={busy} aria-label={`Check the archive on ${a.name}`}>
            Check the archive
          </Button>
        </div>
      )}
      <OnlyThere archive={a} offered={offered} busy={busy} ask={ask} />
      {children}
    </div>
  );
}
