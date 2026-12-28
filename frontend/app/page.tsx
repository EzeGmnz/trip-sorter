"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { SaveStatus, useSession } from "@/components/App";
import { Dialog } from "@/components/Dialog";
import { Picture } from "@/components/Photo";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { api, type TripRow } from "@/lib/api";
import { count } from "@/lib/format";
import { useAction, useLoadWhenVisible, useStore } from "@/lib/hooks";
import { Store } from "@/lib/store";
import styles from "./trips.module.css";

const store = new Store(() => api<{ trips: TripRow[] }>("trips"));

export default function TripsPage() {
  const { owner } = useSession();
  const { data, error } = useStore(store);
  const [adding, setAdding] = useState(false);
  useLoadWhenVisible(store.load);

  const add = owner && (
    <button className="button" onClick={() => setAdding(true)}>
      Add a trip
    </button>
  );

  return (
    <main className="page wide">
      <header className="page-header">
        <h1>Trips</h1>
        <SaveStatus />
        {owner && (
          <Link className="button" href="/people">
            People
          </Link>
        )}
        {!!data?.trips.length && add}
      </header>
      {!data && error && <ErrorNote error={error} retry={store.load} />}
      {!data && !error && <Loading label="Loading trips" />}
      {data?.trips.length === 0 && (
        <Empty title="No trips yet">
          <p className="muted">{owner ? "Add your first trip, then bring in its photos and videos." : "Trips show up here once the owner adds one."}</p>
          {add}
        </Empty>
      )}
      <ul className={styles.trips}>
        {data?.trips.map((trip) => (
          <li key={trip.id}>
            <Link href={`/trips/${trip.id}`}>
              <span className={styles.cover}>{trip.cover !== null && <Picture src={`/files/${trip.cover}/view?v=${trip.cover_v}`} alt="" lazy />}</span>
              <span className={styles.name}>
                <strong>{trip.name}</strong>
                <span className="muted small">
                  {trip.total ? count(trip.total, "item") : "Nothing added yet"}
                  {trip.finished && ", finished"}
                </span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {adding && <AddTrip onClose={() => setAdding(false)} />}
    </main>
  );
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
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button className="button primary" disabled={busy || !name.trim()}>
            Add trip
          </button>
        </div>
      </form>
    </Dialog>
  );
}
