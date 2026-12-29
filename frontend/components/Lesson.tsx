"use client";

import { useCallback, useState } from "react";
import type { Choice } from "@/lib/api";
import { CHOICE_ORDER, CHOICES } from "@/lib/media";
import { deviceStorage } from "@/lib/votes";
import { ChoiceIcon } from "./Icons";
import { Button } from "./ui";
import styles from "./Lesson.module.css";

const SEEN = "trip-sorter:learned";
const WHERE: Record<Choice, string> = { reject: "Left", maybe: "Down", share: "Up", album: "Right" };

/** Open on this device until the first choice, key press or dismissal. */
export function useLesson() {
  const [storage] = useState(() => deviceStorage());
  const [open, setOpen] = useState(() => !storage.get(SEEN));
  const finish = useCallback(() => {
    if (!storage.get(SEEN)) storage.set(SEEN, "1");
    setOpen(false);
  }, [storage]);
  return { open, finish };
}

/** Lies over the photo without catching touches, so swiping works right through it. */
export function Lesson({ onClose }: { onClose: () => void }) {
  return (
    <div className={styles.lesson} role="note" aria-label="How to sort">
      {CHOICE_ORDER.map((choice) => (
        <p key={choice} className={styles[choice]} data-choice={choice}>
          <ChoiceIcon choice={choice} />
          <span>
            <strong>{CHOICES[choice].label}</strong>
            <br />
            {WHERE[choice]}
          </span>
        </p>
      ))}
      <div className={styles.middle}>
        <p>
          Swipe the photo<span className={styles.keys}>, or use the arrow keys</span>
        </p>
        <Button kind="primary" onClick={onClose}>
          Got it
        </Button>
      </div>
    </div>
  );
}
