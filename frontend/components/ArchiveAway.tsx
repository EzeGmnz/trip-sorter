"use client";

import { useState } from "react";
import { api, type Archive, type Archives, type JobResult, type Trip } from "@/lib/api";
import { count, formatSize } from "@/lib/format";
import { isActive, useAction } from "@/lib/hooks";
import { Confirmation, stepAfter, type Step } from "./Confirmations";
import { Places } from "./LinkedRejects";
import { Files, howMany, Problems } from "./Problems";
import { Button } from "./ui";
import styles from "./ArchiveDrive.module.css";

type Folders = NonNullable<JobResult["places"]>;

/** What of a trip is only on this drive, and the way back. */
export function OnlyThere({ archive: a, offered, busy, ask }: { archive: Archive; offered: Archives["offered"]; busy: boolean; ask: (body: object) => Promise<unknown> }) {
  const { files, bytes, lost, without, needed } = a.away;
  if (!files) return null;
  return (
    <>
      <p>
        <strong>
          {count(files, "file is", "files are")} only on {a.name} now.
        </strong>{" "}
        That&apos;s {formatSize(bytes)}. You can still look through the trip and sort it here. {needed ? `To finish it again, bring ${files === 1 ? "it" : "them"} back first${a.connected ? "" : `, with ${a.name} connected`}.` : `The trip can be finished without ${files === 1 ? "it" : "them"}.`}
      </p>
      <div className="actions">
        <Button onClick={() => void ask({ action: "back", archive: a.id })} disabled={busy || !a.connected}>
          Bring back to this Mac
        </Button>
        {lost > 0 && (
          <Button onClick={() => void ask({ action: "without", archive: a.id })} disabled={busy}>
            Go on without {count(lost, "file")}
          </Button>
        )}
        {offered && (
          <Button onClick={() => void ask({ action: "instead" })} disabled={busy}>
            Get {files === 1 ? "it" : "them"} from {offered.label} instead
          </Button>
        )}
      </div>
      <Files files={without} title={(n) => `${n} you'd go on without`} left />
    </>
  );
}

/** Moves what's on a drive from this Mac to the Trash: a check first, and then three confirmations. */
export function FreeMac({ trip, archive: a, onCamera, reload }: { trip: Trip; archive: Archive; onCamera: number; reload: () => Promise<void> }) {
  const { busy, run } = useAction();
  // Only a check started here can lead to moving anything, so an old one is never reused.
  const [checkId, setCheckId] = useState<number>();
  const [removeId, setRemoveId] = useState<number>();
  const [linked, setLinked] = useState(false);
  const [confirming, setConfirming] = useState<Step>();
  const check = trip.jobs.find((j) => j.id === checkId && j.state === "done")?.result;
  const removed = trip.jobs.find((j) => j.id === removeId && j.state === "done")?.result;
  const active = trip.jobs.some(isActive);
  const files = count(check?.files ?? 0, "file");
  const url = `trips/${trip.id}/archive`;

  const start = () =>
    run(async () => {
      setRemoveId(undefined);
      setCheckId((await api<{ job: number }>(url, { action: "remove", archive: a.id, linked })).job);
      await reload();
    });

  async function answer(current: Step, text: string) {
    const next = await api<{ step: number; token?: string; job?: number }>(url, { action: "confirm", token: current.token, answer: text });
    if (next.job) {
      setConfirming(undefined);
      setCheckId(undefined);
      setRemoveId(next.job);
      await reload();
    } else {
      const after = stepAfter(current, next);
      if (after) setConfirming(after);
    }
  }

  return (
    <details className={styles.more}>
      <summary>Free up this Mac</summary>
      <div className="stack">
        <p>Photos that are on {a.name} can go to this Mac&apos;s Trash. First, everything is read again here and on the drive. Nothing is moved during the check.</p>
        {onCamera > 0 && (
          <p>
            {count(onCamera, "file")} of this trip may still be on the camera or card. Free that up first, because the app compares it with this Mac&apos;s copies.
          </p>
        )}
        {removed && (
          <div role="status" className="stack">
            <p>
              Moved {count(removed.removed ?? 0, "file")} to the Trash. {!!removed.removed && "Their space is only free once you empty it."}
            </p>
            {!!removed.problems?.length && <Problems problems={removed.problems} />}
          </div>
        )}
        {check && !!check.token && (
          <div role="status" className="stack">
            <p>
              {check.files ? `${files} (${formatSize(check.bytes ?? 0)}) ${check.files === 1 ? "is" : "are"} the same on ${a.name}, and can go to the Trash.` : "Nothing can go to the Trash."}
              {!!check.problems?.length && ` ${count(howMany(check.problems), "file stays", "files stay")} here.`}
            </p>
            {!!check.places?.length && <Originals places={check.places} />}
            {!!check.problems?.length && <Problems problems={check.problems} />}
            {!!check.files && (
              <Button kind="danger" disabled={active} onClick={() => setConfirming({ step: 1, token: check.token! })}>
                Move to the Trash
              </Button>
            )}
          </div>
        )}
        {trip.sources.some((s) => !s.managed) && (
          <label className={styles.linked}>
            <input
              type="checkbox"
              checked={linked}
              disabled={busy || active}
              onChange={(e) => {
                setLinked(e.target.checked);
                // What was checked before says nothing about this.
                setCheckId(undefined);
              }}
            />
            <span>
              Include originals in linked folders
              <small>Those are your own files, not copies the app made. Only ones on this Mac&apos;s own disk can go.</small>
            </span>
          </label>
        )}
        <Button disabled={busy || active} onClick={() => void start()}>
          {check ? "Check again" : "Check what can go"}
        </Button>
      </div>
      {confirming && (
        <Confirmation
          key={confirming.step}
          step={confirming.step}
          trip={trip.name}
          titles={{ 1: `Move ${files} (${formatSize(check?.bytes ?? 0)}) to the Trash?`, 2: `${a.name} will have the only originals`, 3: "Type the trip name to move them" }}
          last={`Move ${files}`}
          onAnswer={(text) => answer(confirming, text)}
          onClose={() => setConfirming(undefined)}
        >
          {confirming.step === 1 && <p>They go from this Mac to its Trash. Each one is compared with the drive again right before.</p>}
          {confirming.step === 1 && !!check?.places?.length && <Originals places={check.places} />}
          {confirming.step === 2 && <p>If that drive breaks or gets lost, these photos are gone. Make a second backup first, for example on another drive.</p>}
        </Confirmation>
      )}
    </details>
  );
}

/** Originals in the owner's own folders, by folder, because they may not expect those to go. */
const Originals = ({ places }: { places: Folders }) => (
  <>
    <p>That includes originals in folders this trip is linked to, not only copies:</p>
    <Places places={places} />
  </>
);
