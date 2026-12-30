"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, type DriveFolder, type JobResult, type TidyDrive as Tidy, type Trip } from "@/lib/api";
import { arrival, count, formatSize, number } from "@/lib/format";
import { isActive, useAction, useLoadWhenVisible, useReloadAfterJobs, useStore } from "@/lib/hooks";
import { Store } from "@/lib/store";
import { Confirm } from "./Dialog";
import { JobProgress } from "./JobProgress";
import { Files, Problems } from "./Problems";
import { ErrorNote, Loading } from "./States";
import { Stop } from "./Stop";
import { Button, Message } from "./ui";
import styles from "./ArchiveDrive.module.css";

const POLL = 2000;
const PATIENCE = 5 * 60000;
const KINDS = ["drive-check", "drive-trash", "drive-settle", "drive-back", "drive-add"] as const;
const PROBLEM: Record<string, string> = {
  cancelled: "The sign-in was cancelled, so nothing changed.",
  permissions: "To tidy the folder, Trip Sorter needs to be allowed to change files in Google Drive. Sign in again and leave that permission on.",
  failed: "The sign-in didn't work. Try again, and use the Google account that has the folder.",
};

const stores = new Map<number, Store<Tidy>>();
const storeOf = (trip: number) => {
  if (!stores.has(trip)) stores.set(trip, new Store(() => api<Tidy>(`trips/${trip}/drive`)));
  return stores.get(trip)!;
};

/** The folder in Google Drive a trip came from: rejected photos go to Drive's trash, and the finished ones go in. `changed` means the folders here are out of date. */
export function TidyDrive({ trip, changed, reload }: { trip: Trip; changed: boolean; reload: () => Promise<void> }) {
  const store = storeOf(trip.id);
  const { data, error } = useStore(store);
  const { busy, run } = useAction();
  const params = useSearchParams();
  const [problem, setProblem] = useState(() => PROBLEM[params.get("drive") ?? ""]);
  /** Someone just came back from Google's page, and would be at the top of this one. */
  const [arrived] = useState(() => params.has("drive"));
  const [until, setUntil] = useState<number>();
  // Only a list that was made here can be agreed to, so an old one is never used again.
  const [listId, setListId] = useState<number>();
  const active = trip.jobs.some(isActive);
  useLoadWhenVisible(useCallback(() => void store.refresh(), [store]));
  useReloadAfterJobs(trip, () => void store.load());
  useEffect(() => {
    // Shown once, so loading the page again doesn't say it again.
    if (new URLSearchParams(window.location.search).has("drive")) window.history.replaceState(null, "", window.location.pathname);
  }, []);

  const waiting = until !== undefined && !data?.connected;
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => (Date.now() > until ? setUntil(undefined) : !document.hidden && void store.load()), POLL);
    return () => clearInterval(timer);
  }, [waiting, until, store]);

  const connect = () =>
    run(async () => {
      setProblem("");
      const { page } = await api<{ page?: string }>(`trips/${trip.id}/drive`, { action: "connect", from: window.location.origin });
      if (page) window.location.assign(page);
      else setUntil(Date.now() + PATIENCE);
    });
  const disconnect = () => run(async () => store.set({ data: await api<Tidy>(`trips/${trip.id}/drive`, { action: "disconnect" }) }));
  const ask = (body: object) =>
    run(async () => {
      setListId(undefined);
      const { job } = await api<{ job: number }>(`trips/${trip.id}/drive`, body);
      setListId(job);
      await reload();
    });

  const done = !!data?.connected && !changed && data.folders.every((f) => !f.rejected && f.finished?.files === data.album);
  return (
    <Stop title="Tidy Google Drive" state={done ? "done" : "later"} here={arrived && !!data}>
      <JobProgress jobs={trip.jobs} kinds={[...KINDS]} />
      {!data && (error ? <ErrorNote error={error} retry={store.load} /> : <Loading label="Checking Google Drive" />)}
      {problem && <p role="alert">{problem}</p>}
      {data && !data.connected && (
        <>
          <p>This trip came from {data.folders.map((f) => f.label).join(" and ")} in Google Drive. You can remove what you rejected from there and add the finished photos.</p>
          <p>So far Trip Sorter can only look at your files. To tidy the folder it has to be allowed to change them, so sign in once more. Google will say that this includes deleting, but Trip Sorter only moves files to Drive&apos;s trash, and only when you ask.</p>
          <Button onClick={() => void connect()} disabled={busy || waiting}>
            Sign in to Google
          </Button>
          {waiting && (
            <p role="status" className="muted small">
              Finish signing in on your Mac, in the browser window that opened.
            </p>
          )}
        </>
      )}
      {data?.connected && data.open > 0 && !active && (
        <Message actions={<Button onClick={() => void ask({ action: "settle" })}>Look what became of it</Button>}>
          <p>{count(data.open, "photo was", "photos were")} on the way to Drive&apos;s trash when it was interrupted.</p>
        </Message>
      )}
      {data?.connected && changed && (
        <Message>
          <p>The folders on this Mac are out of date. Finish again first, so the folder in Google Drive gets the same.</p>
        </Message>
      )}
      {data?.connected && data.folders.map((f) => <Folder key={f.id} trip={trip} folder={f} album={data.album} changed={changed} busy={busy || active} list={trip.jobs.find((j) => j.id === listId && j.state === "done" && j.result.source === f.id)} ask={ask} />)}
      {data?.connected && (
        <p>
          <span className="muted small">{data.account ? `Signed in as ${data.account}` : "Signed in to Google Drive"}</span>{" "}
          <Button kind="text" className="small" onClick={() => void disconnect()} disabled={busy || active}>
            Disconnect
          </Button>
        </p>
      )}
    </Stop>
  );
}

type FolderProps = { trip: Trip; folder: DriveFolder; album: number; changed: boolean; busy: boolean; /** The last thing that was asked for here. */ list?: Trip["jobs"][number]; ask: (body: object) => Promise<unknown> };

function Folder({ trip, folder: f, album, changed, busy, list, ask }: FolderProps) {
  const checked = list?.kind === "drive-check" ? list.result : undefined;
  const { finished, trash } = f;
  return (
    <div className={styles.archive}>
      <h3>
        <a href={f.url} target="_blank" rel="noreferrer">
          {f.label}
        </a>
      </h3>
      {trash.files > 0 && (
        <>
          <p>
            {count(trash.photos, "rejected photo is", "rejected photos are")} in Drive&apos;s trash{trash.since && `, moved ${arrival(trash.since)}`}. Google deletes what&apos;s in there after 30 days.
          </p>
          <Button onClick={() => void ask({ action: "back", folder: f.id })} disabled={busy}>
            Put {trash.photos === 1 ? "it" : "them"} back
          </Button>
        </>
      )}
      {list?.kind === "drive-back" && <Outcome result={list.result} text={`${count(list.result.back ?? 0, "file is", "files are")} back in the folder.`} />}
      {list?.kind === "drive-trash" && <Outcome result={list.result} text={`Moved ${count(list.result.photos ?? 0, "photo")} to Drive's trash.`} />}
      {f.rejected > 0 && !checked && (
        <>
          <p>{count(f.rejected, "rejected photo")} came from this folder. First see what can go. That changes nothing.</p>
          <Button onClick={() => void ask({ action: "check", folder: f.id })} disabled={busy}>
            See what can go
          </Button>
        </>
      )}
      {f.gone > 0 && !checked && (
        <>
          <p>
            {count(f.gone, "rejected photo isn't", "rejected photos aren't")} on this Mac anymore, so Google Drive can have the last copy. {f.gone === 1 ? "It stays" : "They stay"} there unless you include {f.gone === 1 ? "it" : "them"}.
          </p>
          <Button onClick={() => void ask({ action: "check", folder: f.id, gone: true })} disabled={busy}>
            Include {f.gone === 1 ? "it" : "them"}
          </Button>
        </>
      )}
      {checked && <Checked key={list!.id} trip={trip} id={list!.id} result={checked} busy={busy} ask={ask} />}
      <p>
        {finished
          ? `${count(finished.files, "finished file is", "finished files are")} in ${finished.name} there${finished.files === album ? "" : `, and Album has ${number(album)}`}.`
          : `The ${count(album, "file")} in Album can go in there too, in a folder of their own and in order. Your originals stay as they are.`}
      </p>
      {list?.kind === "drive-add" && (list.result.count !== list.result.total || !!list.result.problems?.length) && <Outcome result={list.result} text={`${number(list.result.count ?? 0)} of ${count(list.result.total ?? 0, "file")} are there and were compared.`} />}
      <div className="actions">
        <Button onClick={() => void ask({ action: "add", folder: f.id })} disabled={busy || changed || !album}>
          {finished ? "Update the finished photos" : "Add the finished photos"}
        </Button>
        {finished && (
          <a className="button" href={finished.url} target="_blank" rel="noreferrer">
            Open them
          </a>
        )}
      </div>
    </div>
  );
}

const Outcome = ({ result, text }: { result: JobResult; text: string }) => (
  <div role="status">
    <p>{text}</p>
    {!!result.problems?.length && <Problems problems={result.problems} />}
  </div>
);

/** What can go, exactly, and what stays and why. */
function Checked({ trip, id, result, busy, ask }: { trip: Trip; id: number; result: JobResult; busy: boolean; ask: FolderProps["ask"] }) {
  const { photos = 0, files = 0, bytes = 0, shared = 0, last = 0, problems = [], token = "" } = result;
  const [names, setNames] = useState<string[]>();
  const [asking, setAsking] = useState(false);
  useEffect(() => {
    let current = true;
    if (photos) api<{ files: string[] }>(`trips/${trip.id}/drive?list=${id}`).then((found) => current && setNames(found.files), () => {});
    return () => {
      current = false;
    };
  }, [trip.id, id, photos]);
  const others = shared > 0 && (
    <p>
      <strong>
        {shared === files ? (files === 1 ? "It's shared" : "All of them are shared") : `${number(shared)} of the files ${shared === 1 ? "is" : "are"} shared`}, so {shared === 1 ? "it disappears" : "they disappear"} for other people too.
      </strong>
    </p>
  );
  const only = last > 0 && (
    <p>
      <strong>{last === 1 ? "1 of the photos isn't" : `${number(last)} of the photos aren't`} on this Mac anymore, so Google Drive can have the last copy.</strong>
    </p>
  );
  return (
    <>
      <div role="status" className="stack">
        <p>{photos ? `${count(photos, "photo")} can go to Drive's trash: ${count(files, "file")}, ${formatSize(bytes)}.` : "Nothing can go to Drive's trash."}</p>
        {others}
        {only}
      </div>
      {names && (
        <details className="problems" data-left>
          <summary>Show the {count(names.length, "file")}</summary>
          <ul>
            {names.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </details>
      )}
      <Files files={problems} title={(n) => `${n} ${problems.length === 1 ? "stays" : "stay"} there`} left />
      {photos > 0 && (
        <Button onClick={() => setAsking(true)} disabled={busy}>
          Move to Drive&apos;s trash
        </Button>
      )}
      {asking && (
        <Confirm title={`Move ${count(photos, "photo")} to Drive's trash?`} confirm="Move to Drive's trash" danger busy={busy} onConfirm={() => void ask({ action: "trash", token }).then(() => setAsking(false))} onClose={() => setAsking(false)}>
          <p>
            {count(files, "file")} ({formatSize(bytes)}) will leave the folder in Google Drive. You can put {files === 1 ? "it" : "them"} back for 30 days. After that Google deletes {files === 1 ? "it" : "them"} for good. Until then {files === 1 ? "it still takes" : "they still take"} up space there.
          </p>
          {others}
          {only}
        </Confirm>
      )}
    </>
  );
}
