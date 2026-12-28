"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import { useSession } from "@/components/App";
import { CameraCleanup } from "@/components/CameraCleanup";
import { Confirm } from "@/components/Dialog";
import { GooglePhotos } from "@/components/GooglePhotos";
import { JobProgress } from "@/components/JobProgress";
import { Page } from "@/components/Page";
import { Problems } from "@/components/Problems";
import { ErrorNote, Loading } from "@/components/States";
import { api, type JobResult, type Problem, type Space } from "@/lib/api";
import { count, formatSize, number } from "@/lib/format";
import { isActive, useAction, useLoadWhenVisible, useMedia, useReloadAfterJobs, useStore, useTrip, useTripId } from "@/lib/hooks";
import { changedSince, countChoices, finishPlan } from "@/lib/media";
import { Store } from "@/lib/store";
import styles from "./finish.module.css";

const spaces = new Map<number, Store<Space>>();
const spaceStore = (id: number) => {
  if (!spaces.has(id)) spaces.set(id, new Store(() => api<Space>(`trips/${id}/space`)));
  return spaces.get(id)!;
};

export default function FinishPage() {
  const id = useTripId();
  const { me, owner, queue, notify } = useSession();
  const { trip, error, reload } = useTrip(id);
  const { items, error: mediaError, reload: reloadMedia } = useMedia(id);
  const { busy, run } = useAction();
  const [undoing, setUndoing] = useState(false);
  const [keptEdited, setKeptEdited] = useState<string[]>([]);
  const [trashed, setTrashed] = useState<{ trashed: number; problems: Problem[] }>();
  const [trashing, setTrashing] = useState(false);
  const store = spaceStore(id);
  const space = useStore(store);
  const loadSpace = useCallback(() => {
    if (owner) void store.load();
  }, [owner, store]);
  useLoadWhenVisible(loadSpace);
  useReloadAfterJobs(trip, () => {
    void reloadMedia();
    loadSpace();
  });
  const back = { href: `/trips/${id}`, label: "trip" };

  if (!owner)
    return (
      <Page title="Finish" back={back}>
        <p>Only the trip owner can finish the trip.</p>
      </Page>
    );
  if (!trip || !items) {
    const failed = (!trip && error) || (!items && mediaError);
    return (
      <Page title="Finish" back={back}>
        {failed ? <ErrorNote error={failed} retry={() => void Promise.all([reload(), reloadMedia()])} /> : <Loading label="Loading trip" />}
      </Page>
    );
  }

  const counts = countChoices(items, me.id);
  const plan = finishPlan(items, trip.sources, me.id);
  const active = trip.jobs.find(isActive);
  const changed = changedSince(items, trip.sources, me.id).length;
  const result = trip.finished ? trip.jobs.find((j) => j.kind === "finish" && j.state === "done")?.result : undefined;
  const nothing = plan.album + plan.inGoogle === 0;

  const finish = () =>
    run(async () => {
      if (!(await queue.flush())) return notify("Some choices aren't saved yet. Try again in a moment.");
      setKeptEdited([]);
      setTrashed(undefined);
      await api(`trips/${id}/finish`, {});
      await reload();
    });

  const undo = () =>
    run(async () => {
      const { kept_edited } = await api<{ kept_edited: string[] }>(`trips/${id}/undo`, {});
      setUndoing(false);
      setKeptEdited(kept_edited);
      await Promise.all([reload(), reloadMedia(), store.load()]);
    });

  const trash = () =>
    run(async () => {
      setTrashed(await api(`trips/${id}/trash`, { confirm: true }));
      setTrashing(false);
      await Promise.all([reloadMedia(), store.load()]);
    });

  return (
    <Page title="Finish" back={back}>
      <JobProgress jobs={trip.jobs} kinds={["import", "analyze", "finish", "check", "erase"]} />
      {keptEdited.length > 0 && (
        <div role="status" className={styles.note}>
          <p>The finish was undone. {count(keptEdited.length, "file")} you had edited stayed in place:</p>
          <ul className="small muted">
            {keptEdited.map((path) => (
              <li key={path}>{path}</li>
            ))}
          </ul>
        </div>
      )}

      {trip.finished ? (
        <section className={styles.first}>
          <h2>The trip is finished</h2>
          {result && <Result result={result} />}
          {changed > 0 ? (
            <div role="status" className={styles.note}>
              <p>
                <strong>The folders are out of date.</strong> {count(changed, "item")} changed since you finished. Finish again to update them{space.data?.album_verified ? ", then upload the album again" : ""}.
              </p>
            </div>
          ) : (
            <p className="muted">If you change a choice or turn a photo, finish again to update the folders. Undo puts everything back.</p>
          )}
          <div className="actions">
            <button className={changed ? "button primary" : "button"} onClick={() => void finish()} disabled={busy || !!active || nothing}>
              Finish again
            </button>
            <button className="button" onClick={() => setUndoing(true)} disabled={busy || !!active}>
              Undo finish
            </button>
          </div>
        </section>
      ) : (
        <section className={styles.first}>
          <h2>What happens when you finish</h2>
          <dl className={`rows ${styles.plan}`}>
            <Line name="Album" value={plan.album}>
              Copies for Google Photos.
              {plan.inGoogle > 0 && ` ${count(plan.inGoogle, "more item is", "more items are")} already there, so ${plan.inGoogle === 1 ? "it isn't" : "they aren't"} copied.`}
            </Line>
            <Line name="Share/Feed" value={plan.feedAndStories}>
              Photos cropped to 4:5 for Instagram posts.
            </Line>
            <Line name="Share/Stories" value={plan.feedAndStories}>
              The same photos cropped to 9:16.
              {plan.shareVideos > 0 && ` ${count(plan.shareVideos, "video")} also ${plan.shareVideos === 1 ? "goes" : "go"} to Feed or Stories by shape, not cropped.`}
            </Line>
            <Line name="Rejects" value={plan.rejectsMoved}>
              {plan.rejectsMoved ? "Copied imports you said no to move here. Nothing is deleted." : "Nothing moves here."}
              {plan.rejectsLeft > 0 && ` ${count(plan.rejectsLeft, "linked file")} you said no to ${plan.rejectsLeft === 1 ? "stays" : "stay"} in place, because linked files never move.`}
            </Line>
          </dl>
          {(counts.todo > 0 || counts.maybe > 0) && (
            <div className={styles.note}>
              <p>
                {[counts.todo > 0 && `${number(counts.todo)} still to sort`, counts.maybe > 0 && `${number(counts.maybe)} marked not sure`].filter(Boolean).join(" and ")}. They&apos;ll stay where they are and won&apos;t go in any folder.
              </p>
              <div className="actions">
                {counts.todo > 0 && (
                  <Link className="button" href={`/trips/${id}/sort`}>
                    Keep sorting
                  </Link>
                )}
                {counts.maybe > 0 && (
                  <Link className="button" href={`/trips/${id}/compare`}>
                    Compare
                  </Link>
                )}
              </div>
            </div>
          )}
          <button className="button primary big" onClick={() => void finish()} disabled={busy || !!active || nothing}>
            {active?.kind === "finish" ? "Finishing" : "Finish trip"}
          </button>
          <p className="muted small">{nothing ? "Mark at least one photo as Album or Share first." : "Only your choices count. You can undo this."}</p>
        </section>
      )}

      {trip.finished && space.data && <GooglePhotos trip={trip} space={space.data} reload={reload} />}

      <section className="section">
        <h2>Space</h2>
        {!space.data && (space.error ? <ErrorNote error={space.error} retry={store.load} /> : <Loading label="Adding up sizes" />)}
        {space.data && (
          <>
            <SpaceList space={space.data} />
            {trashed && (
              <div role="status">
                <p>Moved {count(trashed.trashed, "item")} to the Trash.</p>
                {trashed.problems.length > 0 && <Problems problems={trashed.problems} />}
              </div>
            )}
            {space.data.rejected_count > 0 && (
              <button className="button" onClick={() => setTrashing(true)} disabled={busy || !!active}>
                Move rejects to Trash
              </button>
            )}
          </>
        )}
      </section>

      {space.data && <CameraCleanup key={id} trip={trip} space={space.data} reload={reload} />}

      {undoing && (
        <Confirm title="Undo the finish?" confirm="Undo finish" busy={busy} onConfirm={() => void undo()} onClose={() => setUndoing(false)}>
          <p>Rejects go back to where they were, and the files made in Album and Share are removed. Anything you edited there is kept.</p>
        </Confirm>
      )}
      {trashing && space.data && (
        <Confirm title="Move rejects to Trash?" confirm="Move to Trash" danger busy={busy} onConfirm={() => void trash()} onClose={() => setTrashing(false)}>
          <p>
            {count(space.data.rejected_count, "item")} ({formatSize(space.data.rejected_size)}) will move to the Trash on this Mac. You can still get them back until you empty the Trash.
          </p>
        </Confirm>
      )}
    </Page>
  );
}

function Line({ name, value, children }: { name: string; value: number; children: React.ReactNode }) {
  return (
    <div>
      <dt>
        <strong>{name}</strong>
        <span className="muted small">{children}</span>
      </dt>
      <dd>{number(value)}</dd>
    </div>
  );
}

function Result({ result }: { result: JobResult }) {
  return (
    <>
      <p>
        {count(result.album ?? 0, "item")} in Album, {number(result.share ?? 0)} to share, {count(result.rejected ?? 0, "reject")} moved.
      </p>
      {result.folder && (
        <p>
          The folder is on your Mac:
          <br />
          <span className={styles.path}>{result.folder}</span>
        </p>
      )}
      {!!result.check_crop && <p>{count(result.check_crop, "photo")} may have the subject cut off by the crop. Check {result.check_crop === 1 ? "it" : "them"} in Share before posting.</p>}
      {!!result.in_google?.length && (
        <details className="problems">
          <summary>{count(result.in_google.length, "item was", "items were")} already in Google Photos</summary>
          <ul>
            {result.in_google.map((file, i) => (
              <li key={i}>{file}</li>
            ))}
          </ul>
        </details>
      )}
      {!!result.problems?.length && <Problems problems={result.problems} />}
    </>
  );
}

function SpaceList({ space }: { space: Space }) {
  const rows: [string, number][] = [
    ["Originals", space.originals],
    ["Rejects", space.rejects],
    ["Album", space.album],
    ["Share", space.share],
    ["Previews", space.previews],
    ["Linked, kept elsewhere", space.linked],
  ];
  const largest = Math.max(...rows.map(([, size]) => size), 1);
  return (
    <dl className={styles.space}>
      {rows
        .filter(([name, size]) => size > 0 || name !== "Linked, kept elsewhere")
        .map(([name, size]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{formatSize(size)}</dd>
            {size > 0 && <span aria-hidden="true" style={{ width: `${(size / largest) * 100}%` }} />}
          </div>
        ))}
      <div>
        <dt>Free on this Mac</dt>
        <dd>{formatSize(space.free)}</dd>
      </div>
    </dl>
  );
}
