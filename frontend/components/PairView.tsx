"use client";

import { useLayoutEffect, useRef } from "react";
import type { Item } from "@/lib/api";
import type { Outcome } from "@/lib/compare";
import { arrange } from "@/lib/duel";
import { clock } from "@/lib/format";
import { useSize } from "@/lib/hooks";
import { GLIDE } from "@/lib/motion";
import type { LiveView } from "@/lib/view";
import { AnimatePresence, motion } from "motion/react";
import { pressed } from "./ChoiceBar";
import { CheckIcon } from "./Icons";
import { Shot } from "./Photo";
import { TurnButtons } from "./TurnButtons";
import { Button } from "./ui";
import styles from "./PairView.module.css";

/** Under each photo, for its buttons. */
const BAR = 60;

type Props = {
  /** One or two photos. */
  items: Item[];
  view: LiveView;
  onPick: (outcome: Outcome) => void;
  onTurn: (item: Item, turns: 1 | 3) => void;
  keepLabel?: string;
  /** A few words over a photo, like that it's the sharpest. */
  note?: (item: Item) => string | undefined;
  /** Without the Keep button, for looking at one on its own. */
  bare?: boolean;
};

/** Two photos as large as they fit. They zoom and move together, so the same spot can be compared. */
export function PairView({ items, view, onPick, onTurn, keepLabel = "Keep", note, bare }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const room = useSize(ref);
  /** The button that was pressed with a key. Its photo may leave, and then the keyboard goes on from the one that takes its place. */
  const by = useRef<number>(undefined);
  const shown = items.map((m) => m.id).join();
  useLayoutEffect(() => {
    const at = by.current;
    by.current = undefined;
    if (at !== undefined) ref.current?.querySelector<HTMLElement>(`figure[data-shot="${shown.split(",")[at] ?? shown.split(",")[0]}"] figcaption button`)?.focus({ preventScroll: true });
  }, [shown]);
  const layout = items.length < 2 ? "alone" : arrange(items, room, BAR);
  return (
    <div ref={ref} className={styles.pair} data-layout={layout} data-testid="pair">
      <AnimatePresence mode="popLayout" initial={false}>
        {room.w > 0 &&
          items.map((item, i) => {
            const pick = () => onPick(i ? "second" : "first");
            const said = note?.(item);
            return (
              // The one that stays keeps its place while the other leaves and the next comes in. All of them take presses at once.
              <motion.figure
                key={item.id}
                data-shot={item.id}
                layout="position"
                initial={{ opacity: 0, ...(layout === "column" ? { y: 40 } : { x: 40 }) }}
                animate={{ opacity: 1, x: 0, y: 0 }}
                exit={{ opacity: 0, scale: 0.94, transition: { duration: 0.14 } }}
                transition={GLIDE}
              >
                <div className={styles.photo}>
                  <Shot item={item} like={items[0]} view={view} onTap={pick} />
                  <p className={styles.note}>
                    {item.kind === "video" && "Video, "}
                    {clock(item.taken)}
                    {said && <strong>{said}</strong>}
                  </p>
                  {item.kind === "photo" && <TurnButtons what={item.file} onTurn={(turns) => onTurn(item, turns)} over="corners" />}
                </div>
                {!bare && (
                  <figcaption>
                    <Button
                      className={styles.keep}
                      data-choice="album"
                      aria-label={[`${keepLabel} ${item.file}`, clock(item.taken), said].filter(Boolean).join(", ")}
                      onClick={(e) => {
                        if (!e.detail) by.current = i;
                        pressed(pick)(e);
                      }}
                    >
                      <CheckIcon />
                      {keepLabel}
                    </Button>
                  </figcaption>
                )}
              </motion.figure>
            );
          })}
      </AnimatePresence>
    </div>
  );
}
