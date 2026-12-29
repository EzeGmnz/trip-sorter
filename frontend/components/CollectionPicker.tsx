"use client";

import { useState } from "react";
import type { Item, Named } from "@/lib/api";
import { count } from "@/lib/format";
import { useCollections } from "@/lib/hooks";
import { useSession } from "./App";
import { Dialog } from "./Dialog";
import { CheckIcon } from "./Icons";
import { Button } from "./ui";
import styles from "./PartPicker.module.css";

type Props = { trip: number; items: Item[]; collections: Named[]; /** What they were found with, which is often a good name. */ usual: string; onClose: () => void; onDone: () => void };

/** Puts photos together under a name, wherever they were taken. They stay in their part of the trip too. */
export function CollectionPicker({ trip, items, collections, usual, onClose, onDone }: Props) {
  const { notify } = useSession();
  const { change, busy } = useCollections(trip);
  const [name, setName] = useState(() => usual.charAt(0).toUpperCase() + usual.slice(1));
  const media = items.map((m) => m.id);

  async function put(action: "put" | "take", data: object, said: string) {
    if (!(await change(action, { media, ...data }))) return;
    notify(`${count(media.length, "item")} ${said}`);
    onClose();
    onDone();
  }

  return (
    <Dialog title={items.length === 1 ? "Put this in a collection" : `Put these ${items.length} together`} onClose={onClose}>
      <p className="muted small">A collection gets an album of its own in Google Photos. Its photos stay in their part of the trip as well.</p>
      <ul className={`list ${styles.parts}`}>
        {collections.map((c) => {
          const inside = items.every((m) => m.in.includes(c.id));
          return (
            <li key={c.id}>
              <button disabled={busy} aria-pressed={inside} onClick={() => void (inside ? put("take", { collection: c.id }, `taken out of ${c.name}`) : put("put", { collection: c.id }, `put in ${c.name}`))}>
                {inside ? `Take out of ${c.name}` : c.name}
                {inside && <CheckIcon />}
              </button>
            </li>
          );
        })}
      </ul>
      <form
        className={styles.add}
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) void put("put", { name }, `put in ${name.trim()}`);
        }}
      >
        <input className="input" value={name} onChange={(e) => setName(e.target.value)} aria-label="New collection" placeholder="New collection, like Portugal tiles" maxLength={80} autoComplete="off" />
        <Button kind="primary" disabled={busy || !name.trim()}>
          Add
        </Button>
      </form>
      <div className="dialog-actions">
        <Button data-autofocus onClick={onClose}>
          Cancel
        </Button>
      </div>
    </Dialog>
  );
}
