"use client";

import { useEffect, useLayoutEffect, useState } from "react";
import { api, messageOf, type Space, type Trip } from "@/lib/api";
import { count, formatSize } from "@/lib/format";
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

export function CameraCleanup({ trip, space, looks, reload, refresh }: { trip: Trip; space: Space; /** Copies that a look gave other colors. */ looks: number; reload: () => Promise<void>; /** Asks for `space` again. */ refresh: () => Promise<unknown> }) {
  const { busy, run } = useAction();
  // Only a check started here can lead to deleting, so an old one is never reused.
  const [checkId, setCheckId] = useState<number>();
  const [eraseId, setEraseId] = useState<number>();
  const [confirming, setConfirming] = useState<Step>();
  useLayoutEffect(() => () => setConfirming(undefined), []);

  const check = trip.jobs.find((j) => j.id === checkId);
  const erase = trip.jobs.find((j) => j.id === eraseId);
  const active = trip.jobs.some(isActive);
  const { ids = [], count: total = 0, skipped = 0, bytes = 0, token = "", problems = [] } = (check?.state === "done" && check.result) || {};
  const files = count(total, "file");
  /** There may be something on the camera that this can delete. */
  const left = space.removable + space.leftovers > 0;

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
    <Stop title="Free up the camera" state={!space.album_verified || space.locked ? "later" : erase?.state === "done" || !left ? "done" : "now"}>
      <JobProgress jobs={trip.jobs} kinds={["check", "erase"]} />
      {!space.album_verified ? (
        <>
          <p>Available after the album is confirmed in Google Photos. Google keeps JPEGs only, so this Mac will have the only original RAW files.</p>
          {space.locked && <p role="status">{space.locked}</p>}
          <Button disabled>Check the camera or card</Button>
        </>
      ) : (
        <>
          {left && (
            <>
              <p>First, every file on the camera or card is compared with this Mac&apos;s copy, also the JPEG or sidecar next to a RAW. Nothing is deleted during the check. After that this Mac has the only original RAW files, because Google keeps JPEGs only.</p>
              <Changed looks={looks} />
            </>
          )}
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
          {space.only_there > 0 && (
            <p>
              {count(space.only_there, "reject")} went to the Trash, so this Mac may have no copy of {space.only_there === 1 ? "it" : "them"} anymore. {space.only_there === 1 ? "It stays" : "They stay"} on the camera. Next time, free up the camera before moving rejects to the Trash.
            </p>
          )}
          {!space.locked && check?.state === "done" && (
            <div role="status" className="stack">
              <p>
                {ids.length ? `${files} (${formatSize(bytes)}) match this Mac's copy exactly and can be deleted.` : "No files are safe to delete."}
                {skipped > 0 && ` ${count(skipped, "photo")} didn't match or couldn't be found, and will be left alone.`}
              </p>
              {problems.length > 0 && <Problems problems={problems} />}
              {ids.length > 0 && (
                <Button kind="danger" disabled={active} onClick={() => setConfirming({ step: 1, token })}>
                  Delete from camera or card
                </Button>
              )}
            </div>
          )}
          {space.card_hidden.length > 0 && (
            <>
              <p role="status">
                Deleting was interrupted, so {space.card_hidden.join(", ")} may still be on the card with a hidden name. Connect the card and check it again, then {space.card_hidden.length === 1 ? "it gets its name" : "they get their names"} back.
              </p>
              <Button
                disabled={busy || active}
                onClick={() =>
                  void run(async () => {
                    await api(`trips/${trip.id}/cleanup`, { formatted: true });
                    await refresh();
                  })
                }
              >
                The card was formatted
              </Button>
            </>
          )}
          {!space.locked && space.leftovers > 0 && (
            <p>
              An earlier version of the app deleted {count(space.leftovers, "RAW")} from the card without {space.leftovers === 1 ? "its JPEG or sidecar" : "their JPEGs or sidecars"}. The check looks for {space.leftovers === 1 ? "it" : "them"} too.
            </p>
          )}
          {left ? (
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
          looks={looks}
          onAnswer={(text) => answer(confirming, text)}
          onClose={() => setConfirming(undefined)}
        />
      )}
    </Stop>
  );
}

type StepProps = { step: 1 | 2 | 3; tripName: string; files: string; size: string; looks: number; onAnswer: (text: string) => Promise<void>; onClose: () => void };

function CleanupStep({ step, tripName, files, size, looks, onAnswer, onClose }: StepProps) {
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
      {step === 2 && <p>The originals stay on this Mac.</p>}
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
