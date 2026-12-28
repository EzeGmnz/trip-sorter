"use client";

import type { Item } from "@/lib/api";
import { fileUrl } from "@/lib/api";
import { Picture } from "./Photo";
import styles from "./PhotoSheet.module.css";

/** Whole photos in rows of equal height, never cropped. The first row is larger. */
export function PhotoSheet({ photos }: { photos: Item[] }) {
  const rows = photos.length > 3 ? [photos.slice(0, 2), photos.slice(2)] : [photos];
  return (
    <div className={styles.sheet}>
      {rows.map((row, i) => (
        <div key={i}>
          {row.map((m) => (
            <span key={m.id} style={{ flexGrow: m.w / m.h, aspectRatio: `${m.w} / ${m.h}` }}>
              <Picture src={fileUrl(m, i ? "thumb" : "view")} alt="" lazy />
            </span>
          ))}
        </div>
      ))}
    </div>
  );
}
