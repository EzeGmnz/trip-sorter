"use client";

import { useState } from "react";
import type { Space } from "@/lib/api";
import { count, formatSize } from "@/lib/format";
import { Confirm } from "./Dialog";
import { Button } from "./ui";

/** Rejected photos that are read where they are. They're originals, so they're never part of the app's own rejects and need a yes of their own. */
export function LinkedRejects({ rejects: { places, stay }, disabled, onTrash }: { rejects: Space["linked_rejects"]; disabled: boolean; /** Says whether it worked. */ onTrash: (ids: number[]) => Promise<boolean> }) {
  // What was on the page when it was asked, so nothing that's rejected meanwhile goes along unseen.
  const [asking, setAsking] = useState<typeof places>();
  const total = (all: typeof places) => all.reduce((n, p) => n + p.ids.length, 0);
  const size = (all: typeof places) => all.reduce((n, p) => n + p.size, 0);
  if (!places.length && !stay.length) return null;
  return (
    <div className="stack">
      <h3>Rejected originals</h3>
      {places.length > 0 && (
        <>
          <p>
            <strong>{count(total(places), "reject is an original", "rejects are originals")}, not {total(places) === 1 ? "a copy" : "copies"}.</strong> {total(places) === 1 ? "It's" : "They're"} in {places.length === 1 ? "a folder" : "folders"} this trip is linked to, and {total(places) === 1 ? "stays" : "stay"} there unless you move {total(places) === 1 ? "it" : "them"} to the Trash.
          </p>
          <Places places={places} />
          <Button onClick={() => setAsking(places)} disabled={disabled}>
            Move originals to Trash
          </Button>
        </>
      )}
      {stay.map(({ why, count: n }) => (
        <p key={why} className="muted small">
          {n === 1 ? `1 rejected original stays where it is, because it ${why}.` : `${count(n, "rejected original")} stay where they are, because each ${why}.`}
        </p>
      ))}
      {asking && (
        <Confirm
          title={`Move ${count(total(asking), "original")} to the Trash?`}
          confirm="Move originals to Trash"
          danger
          busy={disabled}
          onConfirm={() => void onTrash(asking.flatMap((p) => p.ids)).then((done) => done && setAsking(undefined))}
          onClose={() => setAsking(undefined)}
        >
          <p>
            <strong>{total(asking) === 1 ? "This is the original, not a copy." : "These are the originals, not copies."}</strong> {formatSize(size(asking))} will move to the Trash on this Mac, with the JPEG, sidecar or Live Photo clip that belongs to each. Once you empty the Trash {total(asking) === 1 ? "it's" : "they're"} gone for good, unless you have another copy.
          </p>
          <Places places={asking} />
        </Confirm>
      )}
    </div>
  );
}

const Places = ({ places }: { places: Space["linked_rejects"]["places"] }) => (
  <ul className="stack small">
    {places.map((p) => (
      <li key={p.folder}>
        {count(p.ids.length, "original")} ({formatSize(p.size)}) in <span style={{ overflowWrap: "anywhere" }}>{p.folder}</span>
        {p.synced && (
          <>
            . <strong>This folder is in {p.synced}, so {p.ids.length === 1 ? "it goes" : "they go"} from there and your other devices too.</strong>
          </>
        )}
      </li>
    ))}
  </ul>
);
