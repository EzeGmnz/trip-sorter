"use client";

import Link from "next/link";
import { api, type Division, type Divisions } from "@/lib/api";
import { count, number } from "@/lib/format";
import { Store } from "@/lib/store";
import { Segmented } from "./ui";
import styles from "./AlbumDivision.module.css";

const stores = new Map<number, Store<Divisions>>();
export const divisionStore = (trip: number) => {
  if (!stores.has(trip)) stores.set(trip, new Store(() => api<Divisions>(`trips/${trip}/finish`)));
  return stores.get(trip)!;
};

const OPTIONS: { value: Division; label: string }[] = [
  { value: "", label: "Not divided" },
  { value: "parts", label: "By part" },
  { value: "days", label: "By day" },
];
/** As many folders as fit without pushing the button that finishes the trip away. */
const SHOWN = 6;

/** How the album is divided the next time the folders are made, and the folders that gives. */
export function AlbumDivision({ trip, divisions, value, onChange }: { trip: number; divisions: Divisions; value: Division; onChange: (value: Division) => void }) {
  const folders = value ? divisions[value] : [];
  const more = folders.length > SHOWN + 1 ? folders.slice(SHOWN) : [];
  return (
    <div className={styles.division}>
      <h3>Divide the album</h3>
      <Segmented label="Divide the album" options={OPTIONS} value={value} onChange={onChange} />
      {folders.length > 0 && (
        <ul className={styles.folders} aria-label="Folders in Album">
          {(more.length ? folders.slice(0, SHOWN) : folders).map((f) => (
            <li key={f.folder}>
              <span>{f.folder}</span>
              <span className="muted">{number(f.count)}</span>
            </li>
          ))}
          {more.length > 0 && (
            <li className="muted">
              <span>{count(more.length, "more folder")}</span>
              <span>{number(more.reduce((n, f) => n + f.count, 0))}</span>
            </li>
          )}
        </ul>
      )}
      <p className="muted small">
        {!value ? (
          "All photos stay together in one folder."
        ) : folders.length ? (
          "Each folder starts with a picture of its name and dates. The album in Google Photos gets the same order."
        ) : value === "parts" ? (
          <>
            No part with photos for the album has a name yet, and no collection has any. <Link href={`/trips/${trip}/parts`}>Name the parts</Link>
          </>
        ) : (
          "Nothing is marked for the album yet."
        )}
      </p>
    </div>
  );
}
