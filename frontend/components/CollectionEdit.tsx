"use client";

import { useEffect, useState } from "react";
import { api, type Collected, type CollectionsAnswer } from "@/lib/api";
import { count } from "@/lib/format";
import { useCollections } from "@/lib/hooks";
import { useSession } from "./App";
import { Confirm, Dialog } from "./Dialog";
import { Button } from "./ui";
import styles from "./PartPicker.module.css";

type Props = { trip: number; collection: number; onClose: () => void; onRemoved: () => void };

/** The name of a collection, its place in the album, and taking it apart again. */
export function CollectionEdit({ trip, collection, onClose, onRemoved }: Props) {
  const { notify } = useSession();
  const { change, busy } = useCollections(trip);
  const [it, setIt] = useState<Collected>();
  const [name, setName] = useState("");
  const [removing, setRemoving] = useState(false);
  useEffect(() => {
    api<CollectionsAnswer>(`trips/${trip}/collections`).then(({ collections }) => {
      const found = collections.find((c) => c.id === collection);
      if (!found) return onClose();
      setIt(found);
      setName(found.name);
    }, notify);
    // Only when it opens. What's typed stays while the page around it changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trip, collection]);
  if (!it) return null;

  const save = async (action: "name" | "section", data: object) => {
    const answer = await change(action, { collection, ...data });
    const now = answer?.collections.find((c) => c.id === collection);
    if (now) setIt(now);
    return !!now;
  };
  /** Shows at once, and goes back if it couldn't be saved. */
  const place = async (on: boolean) => {
    setIt({ ...it, section: on });
    if (!(await save("section", { on }))) setIt({ ...it, section: !on });
  };
  if (removing)
    return (
      <Confirm
        title={`Remove ${it.name}?`}
        confirm="Remove collection"
        busy={busy}
        onClose={() => setRemoving(false)}
        onConfirm={() =>
          void change("remove", { collection }).then((done) => {
            if (!done) return;
            onClose();
            onRemoved();
          })
        }
      >
        <p>
          Its {count(it.count, "item")} stay in the trip, with your choices as they are.{it.album ? " Its album in Google Photos stays there until you delete it, because an app can't." : ""}
        </p>
      </Confirm>
    );
  return (
    <Dialog title={it.name} onClose={onClose}>
      <form
        className={styles.add}
        onSubmit={(e) => {
          e.preventDefault();
          void save("name", { name });
        }}
      >
        <input className="input" value={name} onChange={(e) => setName(e.target.value)} aria-label="Name" maxLength={80} autoComplete="off" />
        <Button disabled={busy || !name.trim() || name.trim() === it.name}>Save</Button>
      </form>
      <label className={styles.section}>
        <input type="checkbox" checked={it.section} disabled={busy} onChange={(e) => void place(e.target.checked)} />
        <span>
          Own section when the album is divided
          <span className="muted small">{it.section ? "In the trip's album its photos are only there, not in their part or day." : "In the trip's album its photos stay in their part or day."} It always has an album of its own in Google Photos.</span>
        </span>
      </label>
      <div className="actions">
        {it.album && (
          <a className="button" href={it.album} target="_blank" rel="noreferrer">
            Open its album
          </a>
        )}
        <Button kind="danger" disabled={busy} onClick={() => setRemoving(true)}>
          Remove
        </Button>
      </div>
      <div className="dialog-actions">
        <Button data-autofocus onClick={onClose}>
          Done
        </Button>
      </div>
    </Dialog>
  );
}
