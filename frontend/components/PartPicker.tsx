"use client";

import { useState } from "react";
import type { Item, Named } from "@/lib/api";
import { count } from "@/lib/format";
import { useParts } from "@/lib/hooks";
import { useSession } from "./App";
import { Dialog } from "./Dialog";
import { CheckIcon } from "./Icons";
import { Button } from "./ui";
import styles from "./PartPicker.module.css";

type Props = { trip: number; items: Item[]; parts: Named[]; onClose: () => void; onDone?: () => void };

/** Puts photos in a part of the trip, an existing one or a new one. Whatever is found later, they stay there. */
export function PartPicker({ trip, items, parts, onClose, onDone }: Props) {
  const { notify } = useSession();
  const { change, busy } = useParts(trip);
  const [name, setName] = useState("");
  const media = items.map((m) => m.id);
  const now = items.every((m) => m.part === items[0]?.part) ? (items[0]?.part ?? null) : undefined;

  async function put(action: "put" | "take", data: object, said: string) {
    if (!(await change(action, { media, ...data }))) return;
    notify(`${count(media.length, "item")} ${said}`);
    onClose();
    onDone?.();
  }

  return (
    <Dialog title={items.length === 1 ? "Which part of the trip?" : `Which part of the trip are these ${items.length} from?`} onClose={onClose}>
      <ul className={`list ${styles.parts}`}>
        {parts.map((p) => (
          <li key={p.id}>
            <button disabled={busy || p.id === now} aria-pressed={p.id === now} onClick={() => void put("put", { part: p.id }, `put in ${p.name}`)}>
              {p.name}
              {p.id === now && <CheckIcon />}
            </button>
          </li>
        ))}
        {now !== null && parts.length > 0 && (
          <li>
            <button className="muted" disabled={busy} onClick={() => void put("take", {}, "taken out")}>
              Not in a part
            </button>
          </li>
        )}
      </ul>
      <form
        className={styles.add}
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) void put("put", { name }, `put in ${name.trim()}`);
        }}
      >
        <input className="input" value={name} onChange={(e) => setName(e.target.value)} aria-label="New part" placeholder="New part, like Sintra" maxLength={80} autoComplete="off" />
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
