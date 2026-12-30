"use client";

import { useState } from "react";
import { api, type Look, type Looks, type Takes } from "@/lib/api";
import { count, inWords } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import { byAdobe, isWhole, looksStore, TAKES } from "@/lib/looks";
import { Confirm, Dialog } from "./Dialog";
import { Problems } from "./Problems";
import { Button } from "./ui";
import styles from "./LookList.module.css";

type Change = { action: "add"; path: string } | { action: "pick" | "folder" } | { action: "name"; id: number; name: string } | { action: "takes"; id: number; takes: Takes } | { action: "remove"; id: number };

/** The owner's looks: loading them from the Mac, naming and removing them, and saying what each is made for. */
export function LookList({ data, onAdded, onChanged }: { data: Looks; onAdded: (id: number) => void; onChanged: () => void }) {
  const { busy, run } = useAction();
  const [waiting, setWaiting] = useState(false);
  const [naming, setNaming] = useState<Look>();
  const [removing, setRemoving] = useState<Look>();
  const [problems, setProblems] = useState<Looks["problems"]>([]);

  const change = (body: Change) =>
    run(async () => {
      const answer = await api<Looks>("looks", body);
      looksStore.set({ data: answer });
      setProblems(answer.problems);
      if (answer.added) onAdded(answer.added);
      else onChanged();
      return true;
    });
  // The window to choose in opens on the Mac, which may be in another room.
  const choose = async (action: "pick" | "folder") => {
    setWaiting(true);
    await change({ action });
    setWaiting(false);
  };

  return (
    <>
      {data.looks.length > 0 && (
        <section>
          <h2>Your looks</h2>
          {data.looks.some(byAdobe) && (
            <p className={`muted ${styles.adobe}`}>Photoshop on your Mac puts Lightroom presets on RAW photos from a Nikon, a few seconds for each. The small pictures above show one once you&apos;ve tried it.</p>
          )}
          <ul className={`list ${styles.looks}`}>
            {data.looks.map((look) => (
              <li key={look.id} aria-label={look.name}>
                <p>
                  <strong>{look.name}</strong>
                  <span className="muted small">
                    {look.file}, {look.size}
                  </span>
                </p>
                {!byAdobe(look) && <Made look={look} busy={busy} onTakes={(takes) => void change({ action: "takes", id: look.id, takes })} />}
                {isWhole(look) && <p className="muted small">It corrects the lens, so it has no strength to set.</p>}
                <div className="actions">
                  <Button onClick={() => setNaming(look)} disabled={busy}>
                    Rename
                  </Button>
                  <Button onClick={() => setRemoving(look)} disabled={busy}>
                    Remove
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h2>Add looks</h2>
        <div className="stack">
          <p className="muted">Looks are files that end in .cube, or Lightroom presets, which end in .xmp. The app keeps its own copy, so the file can move later.</p>
          {problems.length > 0 && <Problems problems={problems} />}
          <div className="actions">
            <Button onClick={() => void choose("pick")} disabled={busy}>
              Choose a file
            </Button>
            <Button onClick={() => void choose("folder")} disabled={busy}>
              Choose a folder
            </Button>
          </div>
          {waiting && <p role="status">A window opened on your Mac. Choose there to continue.</p>}
          {data.nearby.length > 0 && (
            <>
              <h3>Found near your trips</h3>
              <ul className={`list ${styles.nearby}`}>
                {data.nearby.map((f) => (
                  <li key={f.path}>
                    <span>
                      {f.file}
                      <span className="muted small">{f.folder}</span>
                    </span>
                    <Button aria-label={`Add ${f.file}`} onClick={() => void change({ action: "add", path: f.path })} disabled={busy}>
                      Add
                    </Button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      </section>

      {naming && <Rename look={naming} busy={busy} onName={async (name) => (await change({ action: "name", id: naming.id, name })) && setNaming(undefined)} onClose={() => setNaming(undefined)} />}
      {removing && (
        <Confirm title={`Remove ${removing.name}?`} confirm="Remove" danger busy={busy} onConfirm={async () => (await change({ action: "remove", id: removing.id })) && setRemoving(undefined)} onClose={() => setRemoving(undefined)}>
          {removing.trips + removing.photos > 0 && (
            <p>
              {inWords([removing.trips && count(removing.trips, "trip"), removing.photos && count(removing.photos, "photo or video", "photos and videos")].filter((s) => !!s) as string[])} {removing.trips + removing.photos === 1 ? "uses" : "use"} it and will have no
              look. Folders that are already made stay as they are until you finish again.
            </p>
          )}
          <p>Only the app&apos;s copy goes. The file it came from isn&apos;t touched.</p>
        </Confirm>
      )}
    </>
  );
}

/** What a .cube file is made for, which the owner can correct. */
function Made({ look, busy, onTakes }: { look: Look; busy: boolean; onTakes: (takes: Takes) => void }) {
  const known = Object.entries(TAKES).find(([takes]) => takes === look.takes)?.[1];
  return (
    <>
      <label className="field">
        <span className="small">Made for</span>
        <select className="input" value={look.takes} disabled={busy} onChange={(e) => onTakes(e.target.value as Takes)}>
          {!look.takes && <option value="">Choose</option>}
          {Object.entries(TAKES).map(([takes, { label }]) => (
            <option key={takes} value={takes}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <p className="muted small">
        {known ? known.about : "The file doesn't say clearly, and with the wrong answer its colors are wrong. Whoever made it knows."} {look.said && `${look.said}.`}
      </p>
    </>
  );
}

function Rename({ look, busy, onName, onClose }: { look: Look; busy: boolean; onName: (name: string) => void; onClose: () => void }) {
  const [name, setName] = useState(look.name);
  return (
    <Dialog title="Rename the look" onClose={onClose}>
      <form
        className={styles.rename}
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) onName(name);
        }}
      >
        <input className="input" value={name} onChange={(e) => setName(e.target.value)} aria-label="Name" maxLength={80} autoComplete="off" data-autofocus />
        <div className="dialog-actions">
          <Button type="button" onClick={onClose}>
            Cancel
          </Button>
          <Button kind="primary" disabled={busy || !name.trim()}>
            Rename
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
