"use client";

import { useEffect, useState, type ReactNode } from "react";
import { messageOf } from "@/lib/api";
import { Dialog } from "./Dialog";
import { Button } from "./ui";

export type Step = { step: 1 | 2 | 3; token: string };

/** Long enough that a double click on one step can't also press the next. */
const PAUSE = 900;

/** The step after this one, if the Mac took the answer to it. It gives a new token for each, so none can be left out. */
export function stepAfter(current: Step, next: { step: number; token?: string }): Step | undefined {
  return next.token && next.step === current.step && current.step < 3 ? { step: (current.step + 1) as 2 | 3, token: next.token } : undefined;
}

type Props = { step: Step["step"]; trip: string; titles: Record<Step["step"], string>; /** What the last button says. */ last: string; children: ReactNode; onAnswer: (text: string) => Promise<void>; onClose: () => void };

/** One of the three confirmations before files are deleted or go to the Trash. Give it the step as its `key`, so each starts anew. `children` is what's said at this step. */
export function Confirmation({ step, trip, titles, last, children, onAnswer, onClose }: Props) {
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setReady(true), PAUSE);
    return () => clearTimeout(timer);
  }, []);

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
    <Dialog title={titles[step]} onClose={onClose}>
      <p className="muted small">Step {step} of 3</p>
      {children}
      {step === 3 && (
        <label className="field">
          <span>
            Trip name: <strong>{trip}</strong>
          </span>
          <input className="input" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" autoCorrect="off" autoCapitalize="off" spellCheck={false} />
        </label>
      )}
      {error && <p role="alert">{error}</p>}
      <div className="dialog-actions">
        <Button onClick={onClose} data-autofocus>
          Cancel
        </Button>
        <Button kind="danger" disabled={!ready || busy || (step === 3 && typed !== trip)} onClick={() => void confirm()} onKeyDown={(e) => e.key === "Enter" && e.preventDefault()}>
          {step === 3 ? last : "Continue"}
        </Button>
      </div>
    </Dialog>
  );
}
