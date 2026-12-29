"use client";

import { AnimatePresence, motion } from "motion/react";
import { toneStyle, type Color } from "@/lib/color";
import styles from "./Ground.module.css";

/** What's around a photo: its own color, dark enough to judge it by. One fades into the next. */
export const Ground = ({ color }: { color?: Color | null }) => (
  <div className={styles.ground} aria-hidden="true">
    <AnimatePresence initial={false}>
      <motion.span key={color?.join() ?? "none"} data-tone style={toneStyle(color)} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }} />
    </AnimatePresence>
  </div>
);
