"use client";

import { useState } from "react";
import { api, type Job } from "@/lib/api";
import { count, number } from "@/lib/format";
import { isActive, isQuiet, useAction } from "@/lib/hooks";
import { useSession } from "./App";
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
  land: "Getting the map",
  journey: "Making the journey",
};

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
  land: "Getting the map stopped",
  journey: "Making the journey stopped",
};

/** These follow an import by themselves, so they don't make it old news. */
const FOLLOW = ["analyze", "faces", "things", "parts"];
/** These have a page of their own, which says how they went. */
const ELSEWHERE = ["land", "journey"];

/** Tasks that are running, plus the latest of each kind if it failed, and an import that was stopped until something else is done. */
export function JobProgress({ jobs, kinds }: { jobs: Job[]; kinds?: Job["kind"][] }) {
  const { owner } = useSession();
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
            <p role="alert">
              {FAILED[job.kind]}. {job.error}
            </p>
          ) : job.state === "stopped" ? (
            <Stopped result={job.result} />
          ) : (
            <>
              <p style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
                <span>{DOING[job.kind]}</span>
                <span className="muted">{job.state === "stopping" ? "Stopping" : job.state === "queued" ? "Waiting" : job.total > 0 && `${number(job.done)} of ${number(job.total)}`}</span>
              </p>
              <progress aria-label={DOING[job.kind]} max={job.total || 1} value={job.done} />
              {owner && job.kind === "import" && <Stop job={job} />}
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
  const stop = () =>
    run(async () => {
      await api(`jobs/${job.id}/stop`, {});
      setAsked(true);
    });
  return (
    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: "8px 16px" }}>
      <span className="muted small" style={{ flex: "1 1 200px" }}>
        Stopping keeps what&apos;s already here. Importing again carries on from there.
      </span>
      <Button onClick={() => void stop()} disabled={busy || asked || job.state === "stopping"} aria-label="Stop adding photos">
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
