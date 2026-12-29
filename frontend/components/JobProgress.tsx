"use client";

import type { Job } from "@/lib/api";
import { number } from "@/lib/format";
import { isActive } from "@/lib/hooks";

const DOING: Record<Job["kind"], string> = {
  import: "Adding photos and videos",
  analyze: "Getting previews ready",
  finish: "Finishing the trip",
  upload: "Uploading the album",
  check: "Comparing the camera with this Mac",
  erase: "Deleting from the camera or card",
  faces: "Finding people",
  parts: "Finding the parts of the trip",
};

const FAILED: Record<Job["kind"], string> = {
  import: "Adding photos stopped",
  analyze: "Previews stopped",
  finish: "Finishing stopped",
  upload: "The upload stopped",
  check: "The check stopped",
  erase: "Deleting stopped",
  faces: "Finding people stopped",
  parts: "Finding the parts of the trip stopped",
};

/** Tasks that are running, plus the latest of each kind if it failed. */
export function JobProgress({ jobs, kinds }: { jobs: Job[]; kinds?: Job["kind"][] }) {
  // Finding people has its own page.
  const shown = jobs.filter((j) => j.kind !== "faces" && (!kinds || kinds.includes(j.kind)) && (isActive(j) || (j.state === "failed" && jobs.find((k) => k.kind === j.kind) === j)));
  if (!shown.length) return null;
  return (
    <ul className="stack" style={{ justifyItems: "stretch", marginBottom: 24 }}>
      {shown.map((job) => (
        <li key={job.id} className="stack" style={{ justifyItems: "stretch", gap: 8 }}>
          {job.state === "failed" ? (
            <p role="alert">
              {FAILED[job.kind]}. {job.error}
            </p>
          ) : (
            <>
              <p style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
                <span>{DOING[job.kind]}</span>
                <span className="muted">{job.state === "queued" ? "Waiting" : job.total > 0 && `${number(job.done)} of ${number(job.total)}`}</span>
              </p>
              <progress aria-label={DOING[job.kind]} max={job.total || 1} value={job.done} />
            </>
          )}
        </li>
      ))}
    </ul>
  );
}
