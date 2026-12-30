"use client";

import { useLayoutEffect, useRef, type ReactNode } from "react";
import styles from "./share.module.css";

/**
 * Says so while the pictures in it that can be seen aren't the way they're going to be, because the Mac is still making them. The ones before stay until then,
 * so without this a press seems to do nothing. It only changes an attribute, because a list of them would draw again for each one that comes.
 */
export function Working({ says, soon, children }: { says: string; /** Something is about to be asked for. */ soon?: boolean; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const check = () => {
    const room = box.current!.getBoundingClientRect();
    const waits = [...box.current!.querySelectorAll<HTMLImageElement>("img[data-next]")].some((i) => {
      const r = i.getBoundingClientRect();
      return !i.complete && r.bottom > room.top && r.top < room.bottom;
    });
    box.current!.querySelector(":scope > .chip")!.toggleAttribute("data-on", !!soon || waits);
  };
  useLayoutEffect(check);
  return (
    <div ref={box} className={styles.working} onLoadCapture={check} onErrorCapture={check} onScrollCapture={check}>
      {children}
      {/* Someone who can't see the photos isn't waiting for them. */}
      <span className="chip" aria-hidden="true">
        {says}
      </span>
    </div>
  );
}
