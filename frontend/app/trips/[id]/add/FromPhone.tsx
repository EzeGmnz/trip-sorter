"use client";

import { useEffect, useState } from "react";
import { Dialog } from "@/components/Dialog";
import { QrCode } from "@/components/QrCode";
import { ErrorNote, Loading } from "@/components/States";
import { Button, Segmented } from "@/components/ui";
import { api, type AirDrop, type ApiError } from "@/lib/api";
import { arrival, count } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import { Cable } from "./Cable";
import type { Start } from "./start";
import styles from "./add.module.css";

type Way = "wifi" | "airdrop" | "cable";
type Props = { trip: number; airdrop?: AirDrop; setAirdrop: (found: AirDrop) => void; busy: boolean; start: Start; onClose: () => void; nearby: boolean };

/** Three ways to get photos from a phone that's here. A server on the internet only has the first. */
export function FromPhone({ trip, airdrop, setAirdrop, busy, start, onClose, nearby }: Props) {
  const [way, setWay] = useState<Way>("wifi");
  return (
    <Dialog title="From a phone" onClose={onClose}>
      {nearby && (
        <div className={styles.ways}>
          <Segmented
            label="How"
            value={way}
            onChange={setWay}
            options={[
              { value: "wifi", label: "Wi-Fi" },
              { value: "airdrop", label: "AirDrop" },
              { value: "cable", label: "Cable" },
            ]}
          />
        </div>
      )}
      {way === "wifi" && <Scan trip={trip} nearby={nearby} />}
      {way === "airdrop" && <FromAirDrop trip={trip} found={airdrop} setFound={setAirdrop} busy={busy} start={start} />}
      {way === "cable" && <Cable phone busy={busy} start={start} />}
      <div className="dialog-actions">
        <Button data-autofocus onClick={onClose}>
          Done
        </Button>
      </div>
    </Dialog>
  );
}

function Scan({ trip, nearby }: { trip: number; nearby: boolean }) {
  const [address, setAddress] = useState<string>();
  const [error, setError] = useState<ApiError>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    api<{ address: string }>(`trips/${trip}/invite`, {}).then(
      (made) => current && setAddress(made.address),
      (e) => current && setError(e),
    );
    return () => {
      current = false;
    };
  }, [trip, attempt]);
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
  if (!address) return <Loading label="Making a code" />;
  return (
    <div className={styles.scan}>
      <p>Scan this with the phone&apos;s camera{nearby && ", on the same Wi-Fi as this Mac"}. Then choose photos and videos there.</p>
      <QrCode text={address} />
      <p className="muted small">Works for any phone, for 12 hours. It can only add photos to this trip. Live Photos arrive without their video{nearby && ", so use AirDrop or a cable to keep it"}.</p>
    </div>
  );
}

function FromAirDrop({ trip, found, setFound, busy, start }: { trip: number; found?: AirDrop; setFound: (found: AirDrop) => void; busy: boolean; start: Start }) {
  const action = useAction();
  const look = () => action.run(async () => setFound(await api<AirDrop>(`trips/${trip}/airdrop`)));
  const use = (folder: string) => action.run(async () => setFound(await api<AirDrop>(`trips/${trip}/airdrop`, { folder })));
  const other = () =>
    action.run(async () => {
      const { path } = await api<{ path: string }>("choose", { zip: false });
      if (path) setFound(await api<AirDrop>(`trips/${trip}/airdrop`, { folder: path }));
    });
  return (
    <>
      <ol className={styles.steps}>
        <li>On the iPhone, select the photos, tap Share, then Options, and turn on All Photos Data. That keeps originals, places and Live Photos whole.</li>
        <li>Tap AirDrop and choose this Mac.</li>
        <li>{found?.folder ? "What arrived shows here." : "Say where this Mac saves them, so they show here. Nothing in that folder is moved or deleted."}</li>
      </ol>
      {found?.folder ? (
        <>
          <Deliveries found={found} busy={busy} start={start} empty />
          <div className="actions">
            <Button onClick={() => void look()} disabled={action.busy}>
              Look again
            </Button>
            <Button onClick={() => void other()} disabled={action.busy}>
              Look in another folder
            </Button>
          </div>
        </>
      ) : (
        <div className="actions">
          <Button kind="primary" onClick={() => void use("")} disabled={action.busy}>
            In Downloads
          </Button>
          <Button onClick={() => void other()} disabled={action.busy}>
            In another folder
          </Button>
        </div>
      )}
    </>
  );
}

const SHOWN = 4;

/** Each delivery can be added on its own. Nothing is until someone says so. */
export function Deliveries({ found, busy, start, empty }: { found: AirDrop; busy: boolean; start: Start; empty?: boolean }) {
  if (!found.deliveries.length) return empty && <p role="status">Nothing new from AirDrop.</p>;
  return (
    <ul className={`rows ${styles.wide}`} aria-label="From AirDrop">
      {found.deliveries.slice(0, SHOWN).map((d) => (
        <li key={d.from}>
          <span>
            {count(d.count, "item")} from AirDrop
            <br />
            <span className="muted small">{arrival(d.at)}</span>
          </span>
          <Button disabled={busy} onClick={() => start({ kind: "airdrop", location: found.folder, label: "AirDrop", only: [d.from, d.to] })} aria-label={`Add ${count(d.count, "item")} from ${arrival(d.at)}`}>
            Add
          </Button>
        </li>
      ))}
    </ul>
  );
}
