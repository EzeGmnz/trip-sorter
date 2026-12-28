"use client";

import type { MouseEvent } from "react";
import type { Choice } from "@/lib/api";
import { CHOICE_ORDER, CHOICES } from "@/lib/media";
import { ChoiceIcon, UndoIcon } from "./Icons";
import styles from "./ChoiceBar.module.css";

const ARROWS: Record<Choice, [string, string]> = {
  reject: ["ArrowLeft", "←"],
  maybe: ["ArrowDown", "↓"],
  share: ["ArrowUp", "↑"],
  album: ["ArrowRight", "→"],
};

/** The choice a number key makes where the arrows already do something else. */
export const numberChoice = (key: string): Choice | undefined => (/^[1-4]$/.test(key) ? CHOICE_ORDER[Number(key) - 1] : undefined);

/** Drops focus after a mouse or finger press, so the next Space zooms instead of pressing this again. */
export const release = (e: MouseEvent<HTMLElement>) => {
  if (e.detail > 0) e.currentTarget.blur();
};

export const pressed = (action: () => void) => (e: MouseEvent<HTMLElement>) => {
  release(e);
  action();
};

type Props = { value?: Choice | null; onChoose: (choice: Choice) => void; onUndo?: () => void; canUndo?: boolean; disabled?: boolean; keys?: "arrows" | "numbers" };

export function ChoiceBar({ value, onChoose, onUndo, canUndo, disabled, keys }: Props) {
  const keyOf = (choice: Choice) => (keys === "arrows" ? ARROWS[choice] : Array(2).fill(String(CHOICE_ORDER.indexOf(choice) + 1)));
  return (
    <div className={styles.bar} role="group" aria-label="Your choice">
      {onUndo && (
        <button
          className={`${styles.choice} ${styles.undo}`}
          disabled={!canUndo}
          aria-keyshortcuts="z"
          onClick={(e) => {
            release(e);
            onUndo();
          }}
        >
          <UndoIcon />
          <span>Undo</span>
        </button>
      )}
      {CHOICE_ORDER.map((choice) => (
        <button
          key={choice}
          className={styles.choice}
          data-choice={choice}
          disabled={disabled}
          aria-pressed={value === undefined ? undefined : value === choice}
          aria-keyshortcuts={keys ? keyOf(choice)[0] : undefined}
          onClick={(e) => {
            release(e);
            onChoose(choice);
          }}
        >
          <ChoiceIcon choice={choice} />
          <span>
            {CHOICES[choice].label}
            {keys && (
              <kbd aria-hidden="true" className={styles.key}>
                {keyOf(choice)[1]}
              </kbd>
            )}
          </span>
        </button>
      ))}
    </div>
  );
}
