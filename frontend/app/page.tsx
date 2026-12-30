"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { SaveStatus, useSession } from "@/components/App";
import { Dialog } from "@/components/Dialog";
import { MissedChoices } from "@/components/MissedChoices";
import { Picture } from "@/components/Photo";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { Button, ButtonLink } from "@/components/ui";
import { api, fileUrl, type TripRow } from "@/lib/api";
import { toneStyle } from "@/lib/color";
import { count, number } from "@/lib/format";
import { useAction, useLoadWhenVisible, useStore, useTitle } from "@/lib/hooks";
import { keepInView } from "@/lib/picture";
import { Store } from "@/lib/store";
import styles from "./trips.module.css";

const store = new Store(() => api<{ trips: TripRow[] }>("trips"));

export default function TripsPage() {
  const { owner } = useSession();
  const { data, error } = useStore(store);
  useTitle("Trips");
  const [adding, setAdding] = useState(false);
  useLoadWhenVisible(store.load);

  const add = owner && <Button onClick={() => setAdding(true)}>Add a trip</Button>;
  // What's still to do comes first. Each part keeps the newest on top.
  const trips = data && [...data.trips].sort((a, b) => Number(a.finished) - Number(b.finished));

  return (
    <div className="ground">
      <main className="page wide">
        <header className="page-header">
          <h1>Trips</h1>
          <SaveStatus />
          {owner && <ButtonLink href="/people">People</ButtonLink>}
          {!!trips?.length && add}
        </header>
        <MissedChoices />
        {!data && error && <ErrorNote error={error} retry={store.load} />}
        {!data && !error && <Loading label="Loading trips" />}
        {trips?.length === 0 && (
          <Empty title="No trips yet">
            <p className="muted">{owner ? "Add your first trip, then bring in its photos and videos." : "Trips show up here once the owner adds one."}</p>
            {owner && (
              <Button kind="primary" big onClick={() => setAdding(true)}>
                Add a trip
              </Button>
            )}
          </Empty>
        )}
        <ul className={styles.trips}>
          {trips?.map((trip) => (
            <li key={trip.id} data-tone style={toneStyle(trip.cover?.color)}>
              <Link href={`/trips/${trip.id}`}>
                <span className={styles.cover}>{trip.cover && <Picture src={fileUrl(trip.cover, "view")} alt="" lazy style={{ objectPosition: keepInView(trip.cover) }} />}</span>
                <span className={styles.words}>
                  <strong className="display">{trip.name}</strong>
                  <span>{said(trip, owner)}</span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
        {adding && <AddTrip onClose={() => setAdding(false)} />}
      </main>
    </div>
  );
}

/** How far along a trip is, in a few words. */
function said({ total, left, finished, uploaded }: TripRow, owner: boolean) {
  if (!total) return "Nothing added yet";
  if (left) return `${number(left)} of ${number(total)} left to sort`;
  return `${count(total, "item")}, ${!finished ? "all sorted" : uploaded ? "in Google Photos" : owner ? "finished, not in Google Photos" : "finished"}`;
}

function AddTrip({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const { busy, run } = useAction();
  const [name, setName] = useState("");
  return (
    <Dialog title="Add a trip" onClose={onClose}>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          void run(async () => {
            const { id } = await api<{ id: number }>("trips", { name: name.trim() });
            onClose();
            router.push(`/trips/${id}/add`);
          });
        }}
      >
        <label className="field">
          Name
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Lisbon, May 2026" maxLength={100} data-autofocus />
        </label>
        <p className="muted small">This is also the name of its folder on the Mac.</p>
        <div className="dialog-actions">
          <Button type="button" onClick={onClose}>
            Cancel
          </Button>
          <Button kind="primary" disabled={busy || !name.trim()}>
            Add trip
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
