"use client";

import { pressed } from "./ChoiceBar";
import { RotateIcon, RotateLeftIcon } from "./Icons";
import { IconButton } from "./ui";
import styles from "./TurnButtons.module.css";

/** Turns a photo either way. In the corners of a photo each button is on the side it turns to. `over` makes them stand out, for over a photo. */
export function TurnButtons({ onTurn, what = "photo", over }: { onTurn: (turns: 1 | 3) => void; what?: string; over?: "corners" | "together" }) {
  const look = over && "over";
  return (
    <div className={over === "corners" ? styles.corners : over ? styles.floating : styles.inline} role="group" aria-label={`Turn ${what}`}>
      <IconButton className={look} aria-label={`Turn ${what} left`} aria-keyshortcuts="Shift+R" onClick={pressed(() => onTurn(3))}>
        <RotateLeftIcon />
      </IconButton>
      <IconButton className={look} aria-label={`Turn ${what} right`} aria-keyshortcuts="r" onClick={pressed(() => onTurn(1))}>
        <RotateIcon />
      </IconButton>
    </div>
  );
}
