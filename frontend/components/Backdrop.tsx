"use client";

import { AnimatePresence, motion } from "motion/react";
import { fileUrl, type Item } from "@/lib/api";
import styles from "./Backdrop.module.css";

/** The photo itself, blurred and dark, behind one that doesn't fill the screen. It's drawn small, so it costs next to nothing. */
export const Backdrop = ({ item }: { item: Item }) => (
  <div className={styles.backdrop} aria-hidden="true">
    <AnimatePresence initial={false}>
      <motion.img key={item.id} src={fileUrl(item, "thumb")} alt="" draggable={false} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.24 }} />
    </AnimatePresence>
  </div>
);
