"use client";

import { useCallback, useState } from "react";
import { AlbumDivision, divisionStore } from "@/components/AlbumDivision";
import { useSession } from "@/components/App";
import { ArchiveDrive } from "@/components/ArchiveDrive";
import { ForInstagram, instagramStore } from "@/components/ForInstagram";
import { CameraCleanup } from "@/components/CameraCleanup";
import { ContactStrip } from "@/components/ContactStrip";
import { Confirm } from "@/components/Dialog";
import { GooglePhotos } from "@/components/GooglePhotos";
import { JobProgress } from "@/components/JobProgress";
import { LinkedRejects } from "@/components/LinkedRejects";
import { Kept } from "@/components/Kept";
import { Notices } from "@/components/Notices";
import { Page } from "@/components/Page";
import { reviewLink } from "@/components/ReviewLists";
import { Files, Problems } from "@/components/Problems";
import { ErrorNote, Loading } from "@/components/States";
import { Stop, StopAction } from "@/components/Stop";
import { TidyDrive } from "@/components/TidyDrive";
import { Button, ButtonLink, Message } from "@/components/ui";
import { api, type Division, type JobResult, type Problem, type Space } from "@/lib/api";
import { inReview } from "@/lib/filter";
import { count, formatSize, number } from "@/lib/format";
import { isActive, useAction, useLoadWhenVisible, useMedia, useReloadAfterJobs, useStore, useTrip, useTripId } from "@/lib/hooks";
import { changedCopies, changedSince, countChoices, decision, finishPlan, hadBefore, isKept } from "@/lib/media";
import { developing } from "@/lib/looks";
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
  const { items, split, error: mediaError, reload: reloadMedia } = useMedia(id);
  const { busy, run } = useAction();
  const [undoing, setUndoing] = useState(false);
  const [keptEdited, setKeptEdited] = useState<string[]>([]);
  /** Files that undoing left where they were, and why. */
  const [stayed, setStayed] = useState<Problem[]>([]);
  const [trashed, setTrashed] = useState<{ trashed: number; problems: Problem[] }>();
  const [trashing, setTrashing] = useState(false);
  /** What's folded away once the folders are made is open. */
  const [changing, setChanging] = useState(false);
  const [onPhone] = useState(() => /iPhone|iPad|Android/.test(navigator.userAgent));
  const store = spaceStore(id);
  const space = useStore(store);
  const divisions = divisionStore(id);
  const { data: division } = useStore(divisions);
  const [picked, setPicked] = useState<Division>();
  const instagram = instagramStore(id);
  const { data: share } = useStore(instagram);
  const [colors, setColors] = useState<boolean>();
  const hdr = colors ?? share?.hdr;
  const loadSpace = useCallback(() => {
    if (owner) void Promise.all([store.load(), divisions.load(), instagram.load()]);
  }, [owner, store, divisions, instagram]);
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
  // They may move to Rejects, but not to the Trash until the owner has looked at them.
  const unseen = split ? items.filter((m) => inReview("theirno", m, me.id)).length : 0;
  const by = picked ?? division?.by;
  const divide = trip.finished && !!division && (by !== division.made || division.changed > 0);
  /** What HDR videos become was changed here, so the ones in Share are another kind. */
  const recolor = trip.finished && !!share && hdr !== share.hdr;
  const remake = trip.finished ? (share?.changed ?? 0) : 0;
  const shareOld = !!trip.share_changed || remake > 0 || recolor;
  /** The folders don't match what was chosen, so making them again comes before anything else. */
  const again = changed > 0 || divide || shareOld;
  // The last finish stopped halfway, like when the disk was full.
  const failed = trip.jobs.find((j) => j.kind === "finish")?.state === "failed";
  const urgent = again || failed;
  const sharing = plan.feedAndStories + plan.shareVideos;
  // The owner can choose which of them go in the feed and the stories, and only the Mac knows.
  const goes = share?.counts ?? { feed: plan.feedAndStories, reels: plan.shareVideos, stories: sharing };
  const nothing = plan.album + plan.inGoogle === 0;
  const own = trip.parts.length + trip.collections.length;
  const readable = items.filter((m) => !m.error);
  const kept = readable.filter((m) => isKept(decision(m, me.id)));
  const finishing = active?.kind === "finish";

  const finish = () =>
    run(async () => {
      if (!(await queue.flush())) return notify("Some choices aren't saved yet. Try again in a moment.");
      setKeptEdited([]);
      setStayed([]);
      setTrashed(undefined);
      await api(`trips/${id}/finish`, { by, hdr: colors });
      await reload();
    });

  const show = () => run(() => api(`trips/${id}/folder`, {}));

  const undo = () =>
    run(async () => {
      const { kept_edited, problems = [] } = await api<{ kept_edited: string[]; problems?: Problem[] }>(`trips/${id}/undo`, {});
      setUndoing(false);
      setKeptEdited(kept_edited);
      setStayed(problems);
      await Promise.all([reload(), reloadMedia(), store.load(), divisions.load(), instagram.load()]);
    });

  const trash = () =>
    run(async () => {
      setTrashed(await api(`trips/${id}/trash`, { confirm: true, count: space.data?.rejected_count }));
      setTrashing(false);
      await Promise.all([reload(), reloadMedia(), store.load()]);
    });

  const trashLinked = async (linked: string) => {
    await run(async () => {
      setTrashed(await api(`trips/${id}/trash`, { confirm: true, linked }));
      await reloadMedia();
    });
    // Also when it was refused, because then the list is another one by now.
    await Promise.all([reload(), store.load()]);
  };

  return (
    <Page title="Finish" back={back} nav={{ trip: id, on: "Finish" }} wide="full" color={trip.color}>
      <div className={styles.page}>
        <Kept className={styles.kept} items={kept} me={me.id} />
        <div className={styles.side}>
          <Notices trip={trip} reload={reload} />
          {trip.shares_folder.length > 0 && (
            <Message role="status">
              <p>
                <strong>This trip and {trip.shares_folder.join(", ")} have the same folder on this Mac.</strong> An earlier version of the app allowed that. All photos are still there, but whose file is whose can&apos;t be told, so the app won&apos;t move or remove anything in it. To go on, add a trip with another name and import the photos into that one.
              </p>
            </Message>
          )}
          <section className={styles.big}>
            <JobProgress jobs={trip.jobs} kinds={["import", "analyze"]} />
            <p className={`display ${styles.number}`}>{number(kept.length)}</p>
            <p>{kept.length ? (trip.album_verified ? "in the album, and in Google Photos" : `to keep, of the ${number(counts.total)} you took`) : "to keep so far"}</p>
            <ContactStrip className={styles.strip} items={readable} me={me.id} />
          </section>

          {trip.finished ? (
            <Stop title={urgent ? "Update the folders" : "The folders are made"} state={urgent && !finishing ? "now" : "done"}>
              <JobProgress jobs={trip.jobs} kinds={["finish"]} />
              {keptEdited.length > 0 && <KeptEdited files={keptEdited} />}
              {stayed.length > 0 && <Problems problems={stayed} />}
              {result && <Result result={result} />}
              {!finishing && (
                <div className="actions">
                  {!onPhone && (
                    <Button onClick={() => void show()} disabled={busy}>
                      Show in Finder
                    </Button>
                  )}
                  {sharing > 0 && <ButtonLink href={`/trips/${id}/share`}>See the stories and feed</ButtonLink>}
                </div>
              )}
              {changed > 0 ? (
                <Message role="status">
                  <p>
                    <strong>The folders are out of date.</strong> {count(changed, "item")} changed since you finished. Finish again to update them{space.data?.album_verified ? ", then upload the album again" : ""}.
                  </p>
                </Message>
              ) : (
                shareOld && (
                  <Message role="status">
                    <p>
                      <strong>Share is out of date.</strong>{" "}
                      {trip.share_changed ? "You arranged the stories or the feed since you finished." : recolor ? `You chose ${hdr ? "HDR" : "normal colors"} for HDR videos.` : `${count(remake, "item")} would come out differently now.`} Finish again to update it. Files you edited there stay.
                    </p>
                  </Message>
                )
              )}
              {/* Done is done, so what can still be changed about it is folded away until it's wanted. */}
              <details className={styles.more} open={divide || changing}>
                {/* Not from its toggle event, which also comes when the page opens it for a moment. */}
                <summary
                  onClick={(e) => {
                    e.preventDefault();
                    setChanging(!changing);
                  }}
                >
                  Change or undo
                </summary>
                <div className="stack">
                  <p className="muted">If you change a choice or turn a photo, finish again to update the folders. Undo puts everything back.</p>
                  {division && <AlbumDivision trip={id} divisions={division} value={by!} onChange={setPicked} />}
                  {share && <ForInstagram trip={id} plan={share} hdr={hdr!} onHdr={setColors} />}
                  <div className="actions">
                    {!urgent && (
                      <Button onClick={() => void finish()} disabled={busy || !!active || nothing}>
                        Finish again
                      </Button>
                    )}
                    <Button onClick={() => setUndoing(true)} disabled={busy || !!active}>
                      Undo finish
                    </Button>
                  </div>
                </div>
              </details>
              {divide && !active && (
                <p role="status">
                  {by !== division.made ? "Finish again to divide the album this way" : `The parts${trip.collections.length ? " or collections" : ""} changed. Finish again to put ${count(division.changed, "item")} in the right folder`}
                  {space.data?.album_verified ? ", then upload the album again." : "."}
                </p>
              )}
              {urgent && !finishing && plan.presets > 0 && <InPhotoshop n={plan.presets} />}
              {urgent && (
                <Button kind="primary" big onClick={() => void finish()} disabled={busy || !!active || nothing}>
                  Finish again
                </Button>
              )}
            </Stop>
          ) : (
            <Stop title="Make the folders" state="now">
              {keptEdited.length > 0 && <KeptEdited files={keptEdited} />}
              {stayed.length > 0 && <Problems problems={stayed} />}
              <JobProgress jobs={trip.jobs} kinds={["finish"]} />
              {!finishing && (
                <>
                  <dl className={styles.plan}>
                    <Line name="Album" value={plan.album} />
                    <Line name="Share/Feed" value={goes.feed} />
                    {goes.reels > 0 && <Line name="Share/Reels" value={goes.reels} />}
                    <Line name="Share/Stories" value={goes.stories} />
                    <Line name="Rejects" value={plan.rejectsMoved} />
                  </dl>
                  {sharing > 0 && <ArrangeLink trip={id} />}
                  <details className={styles.more}>
                    <summary>What goes where</summary>
                    <ul className="stack">
                      <li>
                        <strong>Album</strong> has copies for Google Photos.{own > 0 && ` There, ${own === 1 ? (trip.parts.length ? "one part of the trip" : "one collection") : `each of the ${number(own)} parts and collections`} also gets its own album.`}
                        {plan.looks > 0 && ` ${count(plan.looks, "of them gets", "of them get")} a look.`}
                        {plan.edited > 0 && ` ${count(plan.edited, "of them is", "of them are")} cropped or adjusted.`}
                      </li>
                      <li>
                        <strong>Share/Feed</strong> has photos cropped to 4:5 for Instagram posts, and <strong>Share/Stories</strong> has them cropped to 9:16, as you choose and arrange them in Stories and feed.
                        {plan.shareVideos > 0 && " Videos go to Share/Reels and Share/Stories, cropped to 9:16."}
                      </li>
                      <li>
                        <strong>Rejects</strong> {plan.rejectsMoved ? "is where rejected imports move." : "stays empty."}
                      </li>
                    </ul>
                  </details>
                  <p>
                    Nothing is deleted.
                    {plan.inGoogle > 0 && ` ${count(plan.inGoogle, "more item is", "more items are")} already in Google Photos, so ${plan.inGoogle === 1 ? "it isn't" : "they aren't"} copied. After uploading, you see here how to add ${plan.inGoogle === 1 ? "it" : "them"} to the album.`}
                    {plan.rejectsLeft > 0 && ` ${count(plan.rejectsLeft, "linked file")} that ${plan.rejectsLeft === 1 ? "was" : "were"} rejected ${plan.rejectsLeft === 1 ? "stays" : "stay"} in place. After finishing, you can choose to move the ones on this Mac to the Trash.`}
                  </p>
                  {(counts.todo > 0 || counts.maybe > 0) && (
                    <Message>
                      <p>
                        {[counts.todo > 0 && `${number(counts.todo)} still to sort`, counts.maybe > 0 && `${number(counts.maybe)} marked not sure`].filter(Boolean).join(" and ")}. They&apos;ll stay where they are and won&apos;t go in any folder.
                      </p>
                      <div className="actions">
                        {counts.todo > 0 && <ButtonLink href={`/trips/${id}/sort`}>Keep sorting</ButtonLink>}
                        {counts.maybe > 0 && <ButtonLink href={`/trips/${id}/compare`}>Compare</ButtonLink>}
                      </div>
                    </Message>
                  )}
                  {unseen > 0 && <Unseen trip={id} n={unseen} split />}
                  {division && <AlbumDivision trip={id} divisions={division} value={by!} onChange={setPicked} />}
                  {share && <ForInstagram trip={id} plan={share} hdr={hdr!} onHdr={setColors} />}
                  {plan.presets > 0 && <InPhotoshop n={plan.presets} />}
                </>
              )}
              <p className="muted small">{nothing ? "Mark at least one photo as Album or Share first." : split ? "What was decided for each photo counts, whoever decided it. You can undo this." : "Only your choices count. You can undo this."}</p>
              <StopAction>
                <Button kind="primary" big onClick={() => void finish()} disabled={busy || !!active || nothing}>
                  {finishing ? "Finishing" : "Finish trip"}
                </Button>
              </StopAction>
            </Stop>
          )}

          {trip.finished && space.data ? (
            <GooglePhotos trip={trip} space={space.data} before={hadBefore(items, trip.sources, me.id)} wait={urgent} reload={reload} />
          ) : (
            <Stop title="Upload to Google Photos" state="later">
              <p className="muted">{trip.finished ? "Adding up sizes" : "Once the folders are made."}</p>
            </Stop>
          )}

          {space.data && <CameraCleanup key={id} trip={trip} space={space.data} looks={changedCopies(items)} reload={reload} refresh={store.load} />}

          {trip.finished && trip.sources.some((s) => s.kind === "drive") && <TidyDrive key={`drive-${id}`} trip={trip} changed={again} reload={reload} />}

          <ArchiveDrive key={`archive-${id}`} trip={trip} changed={again} reload={reload} />

          <section className={styles.space}>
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
                {space.data.rejected_unconfirmed > 0 && <Unseen trip={id} n={space.data.rejected_unconfirmed} split={split} />}
                {space.data.rejected_count > 0 && (
                  <Button onClick={() => setTrashing(true)} disabled={busy || !!active}>
                    Move rejects to Trash
                  </Button>
                )}
                <LinkedRejects rejects={space.data.linked_rejects} disabled={busy || !!active} onTrash={trashLinked} />
              </>
            )}
          </section>
        </div>
      </div>

      {undoing && (
        <Confirm title="Undo the finish?" confirm="Undo finish" busy={busy} onConfirm={() => void undo()} onClose={() => setUndoing(false)}>
          <p>Rejects go back to where they were, and the files made in Album and Share are removed. Anything you edited there is kept, and so are copies of photos whose original isn&apos;t there anymore.</p>
        </Confirm>
      )}
      {trashing && space.data && (
        <Confirm title="Move rejects to Trash?" confirm="Move to Trash" danger busy={busy} onConfirm={() => void trash()} onClose={() => setTrashing(false)}>
          <p>
            {count(space.data.rejected_count, "item")} ({formatSize(space.data.rejected_size)}) will move to the Trash on this Mac. You can still get them back until you empty the Trash.
          </p>
          {space.data.rejects_there > 0 && (
            <p>
              <strong>{count(space.data.rejects_there, "of these is", "of these are")} still on the camera or card and will stay there</strong>, because only files with a copy on this Mac are ever deleted from it. To free that space too, free up the camera first.
            </p>
          )}
        </Confirm>
      )}
    </Page>
  );
}

/** What will be in Share. */
const ArrangeLink = ({ trip }: { trip: number }) => (
  <div className="actions">
    <ButtonLink href={`/trips/${trip}/share`}>See the stories and feed</ButtonLink>
  </div>
);

/** Rejects that only someone else said no to, or that somebody rescued. */
function Unseen({ trip, n, split }: { trip: number; n: number; split: boolean }) {
  return (
    <Message>
      <p>
        {split ? `${count(n, "reject was", "rejects were")} decided or kept by someone else.` : `Someone else kept ${count(n, "photo")} you said no to.`} {n === 1 ? "It" : "They"} can&apos;t go to the Trash until you look and say no too.
      </p>
      <div className="actions">
        <ButtonLink href={reviewLink(trip, "sort", split ? "theirno" : "theypicked")}>Review {n === 1 ? "it" : "them"}</ButtonLink>
      </div>
    </Message>
  );
}

const Line = ({ name, value }: { name: string; value: number }) => (
  <div>
    <dt>{name}</dt>
    <dd>{number(value)}</dd>
  </div>
);

const KeptEdited = ({ files }: { files: string[] }) => (
  <Message role="status">
    <p>The finish was undone. {count(files.length, "file")} you had edited stayed in place:</p>
    <ul className="small muted">
      {files.map((path) => (
        <li key={path}>{path}</li>
      ))}
    </ul>
  </Message>
);

/** What to expect while Photoshop puts presets on, which is most of the time a finish takes then. */
function InPhotoshop({ n }: { n: number }) {
  return (
    <p>
      First Photoshop puts {n === 1 ? "a preset on one photo" : `presets on ${number(n)} photos`}, which takes {developing(n)}. Have nothing open in it, and let it work until it&apos;s done.
    </p>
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
      {!!result.check_crop && (
        <p>
          {count(result.check_crop, "item")} may have a face cut off by the crop. Move {result.check_crop === 1 ? "it" : "them"} in Stories and feed.
        </p>
      )}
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
      {!!result.nobody?.length && <Files files={result.nobody.map((file) => ({ file, problem: "its look works around a person, so that part was left out" }))} title={(files) => `No person was found in ${files}`} />}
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
    <dl>
      {rows
        .filter(([, size]) => size > 0)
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
