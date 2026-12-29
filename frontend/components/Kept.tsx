import type { CSSProperties } from "react";
import { fileUrl, type Item } from "@/lib/api";
import { highlights, spread } from "@/lib/media";
import styles from "./Kept.module.css";

/** More than fill any screen. The rest are cut off below. */
const MOST = 60;

/** Some of the photos that stay, close together. Only to enjoy, so it says nothing to a screen reader. */
export function Kept({ items, me, className }: { items: Item[]; me: number; className?: string }) {
  const some = spread(highlights(items, me, MOST));
  if (!some.length) return null;
  return (
    <ul className={`${styles.kept} ${className ?? ""}`} aria-hidden="true">
      {some.map((m) => (
        <li key={m.id} style={{ "--shape": m.w / m.h } as CSSProperties}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={fileUrl(m, "thumb")} alt="" draggable={false} />
        </li>
      ))}
    </ul>
  );
}
