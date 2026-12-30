"use client";

import { useEffect, useState } from "react";
import { api, type Job } from "@/lib/api";
import { count, number } from "@/lib/format";
import { isActive, isQuiet, useAction } from "@/lib/hooks";
import { say } from "@/lib/say";
import { useSession } from "./App";
import { Problems } from "./Problems";
import { Button } from "./ui";

const DOING: Record<Job["kind"], string> = {
  import: "Adding photos and videos",
  analyze: "Getting previews ready",
  finish: "Finishing the trip",
  upload: "Uploading the album",
  check: "Comparing the camera with this Mac",
  erase: "Deleting from the camera or card",
  faces: "Finding people",
  things: "Looking at what's in the photos",
  parts: "Finding the parts of the trip",
  archive: "Copying to the drive",
  "archive-check": "Reading the archive",
  "remove-check": "Comparing this Mac with the drive",
  remove: "Moving to the Trash",
  "bring-back": "Copying back to this Mac",
  "drive-check": "Comparing this Mac with Google Drive",
  "drive-trash": "Moving to Drive's trash",
  "drive-settle": "Looking what became of it in Google Drive",
  "drive-back": "Putting back in Google Drive",
  "drive-add": "Adding to Google Drive",
  land: "Getting the map",
  journey: "Making the journey",
};

/** What stopping does, for the tasks that can be stopped. */
const STOPPING: Partial<Record<Job["kind"], [what: string, name: string]>> = {
  import: ["Stopping keeps what's already here. Importing again carries on from there.", "Stop adding photos"],
  archive: ["Stopping keeps what's already on the drive. Archiving again carries on from there.", "Stop copying to the drive"],
  "archive-check": ["Stopping changes nothing on the drive.", "Stop the check"],
  "remove-check": ["Stopping changes nothing.", "Stop the check"],
  remove: ["What's in the Trash already stays there. Everything else stays here.", "Stop moving to the Trash"],
  "bring-back": ["Stopping keeps what's already back. Bringing back again carries on from there.", "Stop copying back"],
  "drive-check": ["Stopping changes nothing.", "Stop the check"],
  "drive-trash": ["What's in Drive's trash already stays there. Everything else stays in the folder.", "Stop moving to Drive's trash"],
  "drive-back": ["Stopping keeps what's already back.", "Stop putting back"],
  "drive-add": ["Stopping keeps what's already there. Adding again carries on from there.", "Stop adding to Google Drive"],
};

/** What to say when something with a drive or in Google Drive was stopped. */
function stoppedArchive({ kind, result: { copied = 0, removed = 0, back = 0, photos = 0, added = 0 } }: Job) {
  if (kind === "drive-trash") return `Stopped. ${count(photos, "photo")} went to Drive's trash.`;
  if (kind === "drive-back") return `Stopped. ${count(back, "file is", "files are")} back. Put them back again to go on.`;
  if (kind === "drive-add") return `Stopped. ${count(added, "file was", "files were")} added and ${added === 1 ? "stays" : "stay"} there.`;
  if (kind === "archive") return `Stopped. ${count(copied, "file was", "files were")} copied and ${copied === 1 ? "stays" : "stay"} on the drive. Archive again to go on.`;
  if (kind === "remove") return `Stopped. ${count(removed, "file")} went to the Trash.`;
  if (kind === "bring-back") return `Stopped. ${count(back, "file is", "files are")} back. Bring back again to go on.`;
  return "The check was stopped.";
}

const FAILED: Record<Job["kind"], string> = {
  import: "Adding photos stopped",
  analyze: "Previews stopped",
  finish: "Finishing stopped",
  upload: "The upload stopped",
  check: "The check stopped",
  erase: "Deleting stopped",
  faces: "Finding people stopped",
  things: "Looking at what's in the photos stopped",
  parts: "Finding the parts of the trip stopped",
  archive: "Copying to the drive stopped",
  "archive-check": "The check stopped",
  "remove-check": "The check stopped",
  remove: "Moving to the Trash stopped",
  "bring-back": "Copying back stopped",
  "drive-check": "The check stopped",
  "drive-trash": "Moving to Drive's trash stopped",
  "drive-settle": "Google Drive couldn't be asked",
  "drive-back": "Putting back stopped",
  "drive-add": "Adding to Google Drive stopped",
  land: "Getting the map stopped",
  journey: "Making the journey stopped",
};

/** These follow an import by themselves, so they don't make it old news. */
const FOLLOW = ["analyze", "faces", "things", "parts"];
/** These have a page of their own, which says how they went. */
const ELSEWHERE = ["land", "journey"];

/** Tasks that were running when they last showed. The page often looks quite different once one is done, so this outlives the list. */
const running = new Set<number>();

/** Tasks that are running, plus the latest of each kind if it failed, and an import that was stopped until something else is done. */
export function JobProgress({ jobs, kinds }: { jobs: Job[]; kinds?: Job["kind"][] }) {
  const { owner } = useSession();
  useEffect(() => {
    for (const job of jobs) {
      if (isActive(job)) running.add(job.id);
      // One that failed says so itself.
      else if (running.delete(job.id) && job.state === "done" && !isQuiet(job)) say(`${DOING[job.kind]}: done.`);
    }
  }, [jobs]);
  const news = jobs.find((j) => !FOLLOW.includes(j.kind) && !ELSEWHERE.includes(j.kind));
  // Finding people has its own page, and search says itself how far it is.
  const shown = jobs.filter(
    (j) =>
      !isQuiet(j) &&
      !ELSEWHERE.includes(j.kind) &&
      (!kinds || kinds.includes(j.kind)) &&
      (isActive(j) || (j.state === "failed" && jobs.find((k) => k.kind === j.kind) === j) || (owner && j.state === "stopped" && j === news)),
  );
  if (!shown.length) return null;
  return (
    <ul className="stack" style={{ justifyItems: "stretch", marginBottom: 24 }}>
      {shown.map((job) => (
        <li key={job.id} className="stack" style={{ justifyItems: "stretch", gap: 8 }}>
          {job.state === "failed" ? (
            <>
              <p role="alert">
                {FAILED[job.kind]}. {job.error}
              </p>
              {/* What an import couldn't add is in a list of its own. */}
              {job.kind === "finish" && !!job.result.problems?.length && <Problems problems={job.result.problems} />}
            </>
          ) : job.state === "stopped" && job.kind !== "import" ? (
            <p role="status">{stoppedArchive(job)}</p>
          ) : job.state === "stopped" ? (
            <Stopped result={job.result} />
          ) : (
            <>
              <p style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
                <span>{DOING[job.kind]}</span>
                <span className="muted" style={{ flex: "none" }}>
                  {job.state === "stopping" ? "Stopping" : job.state === "queued" ? "Waiting" : job.total > 0 && `${number(job.done)} of ${number(job.total)}`}
                </span>
              </p>
              <progress aria-label={DOING[job.kind]} max={job.total || 1} value={job.done} />
              {owner && STOPPING[job.kind] && <Stop job={job} />}
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

/** Asks nothing first, because nothing gets lost. */
function Stop({ job }: { job: Job }) {
  const { busy, run } = useAction();
  const [asked, setAsked] = useState(false);
  const [what, name] = STOPPING[job.kind]!;
  const stop = () =>
    run(async () => {
      await api(`jobs/${job.id}/stop`, {});
      setAsked(true);
    });
  return (
    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: "8px 16px" }}>
      <span className="muted small" style={{ flex: "1 1 200px" }}>
        {what}
      </span>
      <Button onClick={() => void stop()} disabled={busy || asked || job.state === "stopping"} aria-label={name}>
        Stop
      </Button>
    </div>
  );
}

function Stopped({ result: { added = 0, phone, waiting = 0 } }: { result: Job["result"] }) {
  return (
    <p role="status">
      Stopped. {added ? `${count(added, "item")} ${added === 1 ? "was" : "were"} added and ${added === 1 ? "stays" : "stay"} in the trip.` : "Nothing was added."}{" "}
      {phone
        ? `${waiting ? `${count(waiting, "more item", "more items")} from ${phone} ${waiting === 1 ? "waits" : "wait"} on this Mac. ` : ""}${phone} won't start it again by itself. To carry on, press Import again on the Add photos page, or scan a new code.`
        : "Import from the same place again to carry on."}
    </p>
  );
}
