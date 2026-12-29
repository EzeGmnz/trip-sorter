"use client";

import { useEffect, useState } from "react";
import { Dialog } from "@/components/Dialog";
import { BackIcon } from "@/components/Icons";
import { ErrorNote, Loading } from "@/components/States";
import { Button, IconButton } from "@/components/ui";
import { api, type Account, type ApiError, type Folder, type Place } from "@/lib/api";
import { count } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import { Row } from "./Row";
import type { Start } from "./start";
import styles from "./add.module.css";

export type Cloud = Place & { account: Account };

/** How to register the app with a service, which its owner does once. */
const SETUP: Partial<Record<Place["kind"], { page: string; steps: string[] }>> = {
  dropbox: {
    page: "https://www.dropbox.com/developers/apps/create",
    steps: ["Choose Scoped access, then Full Dropbox, and give it a name only you use", "Under Permissions, turn on files.metadata.read and files.content.read, and save", "Under Settings, add this redirect address, and leave public clients allowed:"],
  },
};

export function SetUp({ cloud, onClose, onDone }: { cloud: Cloud; onClose: () => void; onDone: () => void }) {
  const { busy, run } = useAction();
  const [key, setKey] = useState("");
  const { page, steps } = SETUP[cloud.kind]!;
  return (
    <Dialog title={`Set up ${cloud.name}`} onClose={onClose}>
      <p>Once, in about 5 minutes. After this, connecting takes one tap.</p>
      <ol className={styles.steps}>
        <li>
          Open{" "}
          <a href={page} target="_blank" rel="noreferrer">
            {cloud.name}&apos;s page for new apps
          </a>
        </li>
        {steps.map((step, i) => (
          <li key={step}>
            {step}
            {i === steps.length - 1 && <code className={styles.address}>{cloud.account.callback}</code>}
          </li>
        ))}
        <li>Copy the app key and paste it here</li>
      </ol>
      <form
        className={styles.key}
        onSubmit={(e) => {
          e.preventDefault();
          void run(async () => {
            await api(`sources/${cloud.kind}`, { action: "setup", key });
            onDone();
          });
        }}
      >
        <input className="input" value={key} onChange={(e) => setKey(e.target.value)} aria-label="App key" placeholder="App key" autoComplete="off" autoCapitalize="off" spellCheck={false} />
        <Button kind="primary" disabled={busy || !key.trim()}>
          Connect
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

type ChooseProps = { cloud: Cloud; busy: boolean; start: Start; onClose: () => void; onDisconnect: () => void };

/** The folders of a cloud, one at a time. */
export function ChooseFolder({ cloud, busy, start, onClose, onDisconnect }: ChooseProps) {
  const [trail, setTrail] = useState<{ id: string; name: string }[]>([]);
  const here = trail.at(-1);
  return (
    <Dialog title={here?.name ?? cloud.name} onClose={onClose}>
      {here && (
        <IconButton className={styles.up} onClick={() => setTrail(trail.slice(0, -1))} aria-label={`Back to ${trail.at(-2)?.name ?? cloud.name}`}>
          <BackIcon />
        </IconButton>
      )}
      <Inside key={here?.id} cloud={cloud} at={here?.id ?? ""} open={(folder) => setTrail([...trail, folder])} />
      {!here && (
        <p className={styles.account}>
          <span className="muted small">{cloud.account.name ? `Signed in as ${cloud.account.name}` : `Signed in to ${cloud.name}`}. Nothing there is ever changed or deleted.</span>
          <Button kind="text" className="small" onClick={onDisconnect} disabled={busy}>
            Disconnect
          </Button>
        </p>
      )}
      <div className="dialog-actions">
        <Button data-autofocus onClick={onClose}>
          Cancel
        </Button>
        {here && (
          <Button kind="primary" disabled={busy} onClick={() => start({ kind: cloud.kind, location: here.id, label: here.name })}>
            Import this folder
          </Button>
        )}
      </div>
    </Dialog>
  );
}

function Inside({ cloud, at, open }: { cloud: Cloud; at: string; open: (folder: { id: string; name: string }) => void }) {
  const [found, setFound] = useState<Folder>();
  const [error, setError] = useState<ApiError>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    api<Folder>(`sources/${cloud.kind}/folder?at=${encodeURIComponent(at)}`).then(
      (folder) => current && setFound(folder),
      (e) => current && setError(e),
    );
    return () => {
      current = false;
    };
  }, [cloud.kind, at, attempt]);
  if (error)
    return (
      <ErrorNote
        error={error}
        retry={() => {
          setError(undefined);
          setAttempt(attempt + 1);
        }}
      />
    );
  if (!found) return <Loading label="Loading folders" />;
  return (
    <>
      {at && (
        <p className="muted" role="status">
          {found.photos ? `${count(found.photos, "photo or video", "photos and videos")} here.` : "No photos directly in here."}
          {found.folders.length > 0 && " Folders inside are imported too."}
        </p>
      )}
      {found.folders.length > 0 && (
        <ul className={`list ${styles.folders}`} aria-label="Folders">
          {found.folders.map((f) => (
            <Row key={f.id} title={f.name} onClick={() => open(f)} />
          ))}
        </ul>
      )}
      {!at && !found.folders.length && <p role="status">There are no folders in this {cloud.name}. Put the photos in one first.</p>}
    </>
  );
}
