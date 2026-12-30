"use client";

import type { Item } from "@/lib/api";
import { count, dayName } from "@/lib/format";
import { byDay } from "@/lib/media";
import { ItemPicture } from "./Photo";
import styles from "./GooglePhotos.module.css";

/** What the owner chose for the album but had in Google Photos before. An app can only put its own uploads in an album, so this shows them which ones to add. */
export function AddYourself({ items }: { items: Item[] }) {
  const n = items.length;
  if (!n) return null;
  return (
    <details className={styles.yourself}>
      <summary>{count(n, "item")} to add to the album yourself</summary>
      <div className="stack">
        <p className="muted">
          {n === 1 ? "It was" : "They were"} in your Google Photos library before, so {n === 1 ? "it wasn't" : "they weren't"} uploaded again. Google lets you put {n === 1 ? "it" : "them"} in the album, but not an app.
        </p>
        <ol className={styles.steps}>
          <li>Open the album, and press &ldquo;Add to album&rdquo; there</li>
          <li>Pick {n === 1 ? "the one" : "the ones"} you see here. Google Photos has them under the same days</li>
          <li>Press &ldquo;Done&rdquo;, or &ldquo;Add&rdquo; on an iPhone</li>
        </ol>
        {byDay(items).map(({ day, items }) => (
          <section key={day} className={styles.day}>
            <h3>{day ? dayName(day) : "No date"}</h3>
            <ul>
              {items.map((m) => (
                <li key={m.id}>
                  <ItemPicture item={m} name="thumb" alt={m.file} lazy />
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </details>
  );
}
