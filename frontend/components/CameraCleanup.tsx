"use client";

import { useEffect, useLayoutEffect, useState } from "react";
import { api, messageOf, type Space, type Trip } from "@/lib/api";
import { count, formatSize, number } from "@/lib/format";
import { isActive, useAction } from "@/lib/hooks";
import { Dialog } from "./Dialog";
import { JobProgress } from "./JobProgress";
import { Problems } from "./Problems";
import { Stop } from "./Stop";
import { Button } from "./ui";

type Step = { step: 1 | 2 | 3; token: string };

/** Long enough that a double click on one step can't also press the next. */
const PAUSE = 900;

/** Said wherever files on a camera may go, so nobody counts on Google for the original. */
const Changed = ({ looks }: { looks: number }) =>
  looks > 0 && (
    <p>
      {count(looks, "copy has", "copies have")} a look, so Google Photos has {looks === 1 ? "it" : "them"} with changed colors. {looks === 1 ? "Its original is" : "The originals are"} only on this Mac.
    </p>
  );

export function CameraCleanup({ trip, space, looks, reload }: { trip: Trip; space: Space; /** Copies that a look gave other colors. */ looks: number; reload: () => Promise<void> }) {
  const { busy, run } = useAction();
  // Only a check started here can lead to deleting, so an old one is never reused.
  const [checkId, setCheckId] = useState<number>();
  const [eraseId, setEraseId] = useState<number>();
  const [confirming, setConfirming] = useState<Step>();
  useLayoutEffect(() => () => setConfirming(undefined), []);

  const check = trip.jobs.find((j) => j.id === checkId);
  const erase = trip.jobs.find((j) => j.id === eraseId);
  const active = trip.jobs.some(isActive);
  const { ids = [], skipped = 0, bytes = 0, token = "", trashed = 0 } = (check?.state === "done" && check.result) || {};
  const files = count(ids.length, "file");

  const startCheck = () =>
    run(async () => {
      setEraseId(undefined);
      setCheckId((await api<{ job: number }>(`trips/${trip.id}/cleanup`, { start: true })).job);
      await reload();
    });

  async function answer(current: Step, text: string) {
    const next = await api<{ step: number; token?: string; job?: number }>(`trips/${trip.id}/cleanup`, { ids, token: current.token, answer: text });
    if (next.job) {
      setConfirming(undefined);
      setCheckId(undefined);
      setEraseId(next.job);
      await reload();
    } else if (next.token && next.step === current.step && current.step < 3) {
      setConfirming({ step: (current.step + 1) as 2 | 3, token: next.token });
    }
  }

  return (
    <Stop title="Free up the camera" state={!space.album_verified || space.locked ? "later" : erase?.state === "done" || !space.removable ? "done" : "now"}>
      <JobProgress jobs={trip.jobs} kinds={["check", "erase"]} />
      {!space.album_verified ? (
        <>
          <p>Available after the album is confirmed in Google Photos. Google keeps JPEGs only, so your original RAW files must stay on this Mac.</p>
          {space.locked && <p role="status">{space.locked}</p>}
          <Button disabled>Check the camera or card</Button>
        </>
      ) : (
        <>
          <p>Your original RAW files must stay on this Mac, because Google keeps JPEGs only. First, every file on the camera or card is compared with this Mac&apos;s copy. Nothing is deleted during the check.</p>
          <Changed looks={looks} />
          {erase?.state === "done" && (
            <div role="status">
              <p>Deleted {count(erase.result.deleted ?? 0, "file")} from the camera or card.</p>
              {!!erase.result.problems?.length && <Problems problems={erase.result.problems} />}
            </div>
          )}
          {space.locked && (
            <p role="status">
              <strong>Locked for now.</strong> {space.locked}
            </p>
          )}
          {!space.locked && space.later > 0 && <p>{count(space.later, "file was", "files were")} added after the trip was finished. {space.later === 1 ? "It stays" : "They stay"} on the camera until you finish again and upload the album.</p>}
          {!space.locked && check?.state === "done" && (
            <div role="status" className="stack">
              <p>
                {ids.length ? `${files} (${formatSize(bytes)}) match this Mac's copy exactly and can be deleted.` : "No files are safe to delete."}
                {skipped > 0 && ` ${count(skipped, "file")} didn't match or couldn't be found, and will be left alone.`}
              </p>
              {ids.length > 0 && (
                <Button kind="danger" disabled={active} onClick={() => setConfirming({ step: 1, token })}>
                  Delete from camera or card
                </Button>
              )}
            </div>
          )}
          {space.removable > 0 ? (
            <Button disabled={busy || active || !!space.locked} onClick={() => void startCheck()}>
              {check ? "Check again" : "Check the camera or card"}
            </Button>
          ) : (
            <p className="muted">Nothing from this trip is left to delete on the camera or card.</p>
          )}
        </>
      )}
      {confirming && (
        <CleanupStep
          key={confirming.step}
          step={confirming.step}
          tripName={trip.name}
          files={files}
          size={formatSize(bytes)}
          total={ids.length}
          trashed={trashed}
          looks={looks}
          onAnswer={(text) => answer(confirming, text)}
          onClose={() => setConfirming(undefined)}
        />
      )}
    </Stop>
  );
}

type StepProps = { step: 1 | 2 | 3; tripName: string; files: string; size: string; total: number; trashed: number; looks: number; onAnswer: (text: string) => Promise<void>; onClose: () => void };

function CleanupStep({ step, tripName, files, size, total, trashed, looks, onAnswer, onClose }: StepProps) {
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setReady(true), PAUSE);
    return () => clearTimeout(timer);
  }, []);

  const title = {
    1: `Delete ${files} (${size}) from the camera or card?`,
    2: "These files can't be recovered from the camera",
    3: "Type the trip name to delete",
  }[step];

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      await onAnswer(step === 3 ? typed : "yes");
    } catch (e) {
      setError(messageOf(e));
      setBusy(false);
    }
  }

  return (
    <Dialog title={title} onClose={onClose}>
      <p className="muted small">Step {step} of 3</p>
      {step < 3 && trashed > 0 && (
        <p>
          <strong>{trashed === total ? `${trashed === 1 ? "This is a reject" : "All of these are rejects"}` : `${number(trashed)} of these ${trashed === 1 ? "is a reject" : "are rejects"}`} you moved to the Trash.</strong> After this{" "}
          {trashed === 1 ? "it" : "they"} can only be recovered from there, and not at all once the Trash is emptied.
        </p>
      )}
      {step === 2 && total > trashed && <p>{trashed ? `The other ${count(total - trashed, "original")} ${total - trashed === 1 ? "stays" : "stay"} on this Mac.` : "The originals stay on this Mac."}</p>}
      {step === 2 && <Changed looks={looks} />}
      {step === 3 && (
        <label className="field">
          <span>
            Trip name: <strong>{tripName}</strong>
          </span>
          <input className="input" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" autoCorrect="off" autoCapitalize="off" spellCheck={false} />
        </label>
      )}
      {error && <p role="alert">{error}</p>}
      <div className="dialog-actions">
        <Button onClick={onClose} data-autofocus>
          Cancel
        </Button>
        <Button kind="danger" disabled={!ready || busy || (step === 3 && typed !== tripName)} onClick={() => void confirm()} onKeyDown={(e) => e.key === "Enter" && e.preventDefault()}>
          {step === 3 ? `Delete ${files}` : "Continue"}
        </Button>
      </div>
    </Dialog>
  );
}
