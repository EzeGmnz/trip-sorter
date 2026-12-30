"use client";

import { useEffect, useRef, useState } from "react";
import { Dialog } from "@/components/Dialog";
import { BackIcon } from "@/components/Icons";
import { ErrorNote, Loading } from "@/components/States";
import { Button, IconButton } from "@/components/ui";
import { api, type Account, type ApiError, type Folder, type Place } from "@/lib/api";
import { count } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import { TurnOn } from "./GooglePicker";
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
  // Some places in Google Drive only show what's in them.
  const [found, setFound] = useState<{ at?: string; folder: Folder }>();
  const whole = found && found.at === here?.id && found.folder.whole !== false ? found.folder : undefined;
  const drive = cloud.kind === "drive";
  return (
    <Dialog title={here?.name ?? cloud.name} onClose={onClose}>
      {here && (
        <IconButton className={styles.up} onClick={() => setTrail(trail.slice(0, -1))} aria-label={`Back to ${trail.at(-2)?.name ?? cloud.name}`}>
          <BackIcon />
        </IconButton>
      )}
      <Inside key={here?.id} cloud={cloud} at={here?.id ?? ""} open={(folder) => setTrail([...trail, folder])} onFound={(folder) => setFound({ at: here?.id, folder })} />
      {!here && drive && <PasteLink cloud={cloud} open={(folder) => setTrail([folder])} />}
      {!here && (
        <p className={styles.account}>
          <span className="muted small">
            {cloud.account.name ? `Signed in as ${cloud.account.name}` : `Signed in to ${cloud.name}`}. {cloud.kind === "drive" ? "Importing changes nothing there." : "Nothing there is ever changed or deleted."}
          </span>
          <Button kind="text" className="small" onClick={onDisconnect} disabled={busy}>
            Disconnect
          </Button>
        </p>
      )}
      <div className="dialog-actions">
        <Button data-autofocus onClick={onClose}>
          Cancel
        </Button>
        {here && whole && (
          // Without photos right here, opening one of its folders is what most people came for. All of My Drive is rarely a trip.
          <Button kind={whole.photos ? "primary" : "plain"} disabled={busy} onClick={() => start({ kind: cloud.kind, location: here.id, label: here.name })}>
            {whole.photos || !whole.folders.length ? "Import this folder" : `Import all of ${here.name}`}
          </Button>
        )}
      </div>
    </Dialog>
  );
}

/** The other way to a folder, when somebody sent a link or it's open in another tab. */
function PasteLink({ cloud, open }: { cloud: Cloud; open: (folder: { id: string; name: string }) => void }) {
  const { busy, run } = useAction();
  const [link, setLink] = useState("");
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        void run(async () => {
          const { id, name } = await api<Folder>(`sources/${cloud.kind}/folder?at=${encodeURIComponent(link.trim())}`);
          if (id && name) open({ id, name });
        });
      }}
    >
      <label className="field">
        <span>Or paste the link of a folder</span>
        <span className={styles.key}>
          <input className="input" type="url" value={link} onChange={(e) => setLink(e.target.value)} placeholder="https://drive.google.com/…" autoComplete="off" autoCapitalize="off" spellCheck={false} />
          <Button disabled={busy || !link.trim()}>Open</Button>
        </span>
      </label>
    </form>
  );
}

type InsideProps = { cloud: Cloud; at: string; open: (folder: { id: string; name: string }) => void; onFound: (found: Folder) => void };

function Inside({ cloud, at, open, onFound }: InsideProps) {
  const [found, setFound] = useState<Folder>();
  const [error, setError] = useState<ApiError>();
  const [attempt, setAttempt] = useState(0);
  const tell = useRef(onFound);
  useEffect(() => {
    tell.current = onFound;
  });
  useEffect(() => {
    let current = true;
    api<Folder>(`sources/${cloud.kind}/folder?at=${encodeURIComponent(at)}`).then(
      (folder) => {
        if (!current) return;
        setFound(folder);
        tell.current(folder);
      },
      (e) => current && setError(e),
    );
    return () => {
      current = false;
    };
  }, [cloud.kind, at, attempt]);
  if (error)
    return (
      <>
        <ErrorNote
          error={error}
          retry={() => {
            setError(undefined);
            setAttempt(attempt + 1);
          }}
        />
        {error.message.includes("Google Drive API") && (
          <p>
            <TurnOn api="drive" />.
          </p>
        )}
      </>
    );
  if (!found) return <Loading label="Loading folders" />;
  return (
    <>
      {at && found.whole !== false && (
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
      {(!at || found.whole === false) && !found.folders.length && <p role="status">{at ? "There are no folders here." : `There are no folders in this ${cloud.name}. Put the photos in one first.`}</p>}
    </>
  );
}
