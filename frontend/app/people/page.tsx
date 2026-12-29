"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useSession } from "@/components/App";
import { Confirm, Dialog } from "@/components/Dialog";
import { NextIcon } from "@/components/Icons";
import { Page } from "@/components/Page";
import { QrCode } from "@/components/QrCode";
import { ErrorNote, Loading } from "@/components/States";
import { Button } from "@/components/ui";
import { api, type Person, type PersonRow } from "@/lib/api";
import { count, showCode } from "@/lib/format";
import { useAction, useLoadWhenVisible, useStore } from "@/lib/hooks";
import { Store } from "@/lib/store";
import styles from "./people.module.css";

type Invite = { person: Person; code: string; address: string };

const MINUTES = 10;
const store = new Store(() => api<{ people: PersonRow[]; address: string }>("people"));

export default function PeoplePage() {
  const { me, owner } = useSession();
  const { data, error } = useStore(store);
  const { busy, run } = useAction();
  const [name, setName] = useState("");
  const [invite, setInvite] = useState<Invite>();
  const [leaving, setLeaving] = useState<PersonRow>();
  useLoadWhenVisible(store.load);

  if (!owner)
    return (
      <Page title="People" back={{ href: "/", label: "trips" }}>
        <p>Only the trip owner can add people.</p>
      </Page>
    );

  const connect = (who: { person: number } | { name: string }) =>
    run(async () => {
      setInvite(await api<Invite>("people", who));
      setName("");
      await store.load();
    });

  return (
    <Page title="People" back={{ href: "/", label: "trips" }}>
      <section className={styles.who} aria-label="Who can sort">
        {!data && (error ? <ErrorNote error={error} retry={store.load} /> : <Loading label="Loading people" />)}
        <ul>
          {data?.people.map((p) => (
            <li key={p.id} className={styles.person} data-ground="surface">
              <span>
                <strong className="display">{p.name}</strong> {p.id === me.id && <span className="muted">(you)</span>}
                <br />
                <span className="muted small">{p.devices ? count(p.devices, "device") : "Not connected yet"}</span>
              </span>
              <span className="actions">
                <Button disabled={busy} onClick={() => void connect({ person: p.id })} aria-label={`Connect a device for ${p.name}`}>
                  Connect a device
                </Button>
                {p.devices > 0 && (
                  <Button onClick={() => setLeaving(p)} aria-label={`Sign out devices for ${p.name}`}>
                    Sign out devices
                  </Button>
                )}
              </span>
            </li>
          ))}
        </ul>
        {(data?.people.length ?? 0) > 1 && <p className="muted small">Everyone sorts on their own, and sees someone else&apos;s choice for a photo only after making theirs.</p>}
      </section>

      <form
        className={styles.add}
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) void connect({ name: name.trim() });
        }}
      >
        <label className="field">
          <span className="display">Add a person</span>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Their name" maxLength={60} autoComplete="off" />
        </label>
        <Button kind="primary" disabled={busy || !name.trim()}>
          Get a code
        </Button>
      </form>

      <Link className={styles.assistants} href="/assistants">
        <span>
          <strong className="display">Assistants</strong>
          <span>Let Claude, Devin or another AI assistant look at your trips and suggest choices</span>
        </span>
        <NextIcon />
      </Link>

      {invite && (
        <InviteDialog
          invite={invite}
          onClose={() => {
            setInvite(undefined);
            void store.load();
          }}
        />
      )}
      {leaving && (
        <Confirm
          title={`Sign out ${leaving.id === me.id ? "all your devices" : `${leaving.name}'s devices`}?`}
          confirm="Sign out"
          busy={busy}
          onClose={() => setLeaving(undefined)}
          onConfirm={() =>
            void run(async () => {
              await api(`people/${leaving.id}`, undefined, { method: "DELETE" });
              setLeaving(undefined);
              await store.load();
            })
          }
        >
          <p>{leaving.id === me.id ? "This includes the device you're using now. You'll need a new code from the Mac to come back." : "Their choices are kept. They'll need a new code to connect again."}</p>
        </Confirm>
      )}
    </Page>
  );
}

function InviteDialog({ invite, onClose }: { invite: Invite; onClose: () => void }) {
  const [expired, setExpired] = useState(false);
  const link = `${invite.address}/pair?code=${invite.code}`;
  useEffect(() => {
    const timer = setTimeout(() => setExpired(true), MINUTES * 60000);
    return () => clearTimeout(timer);
  }, []);
  return (
    <Dialog title={`Connect ${invite.person.name}'s device`} onClose={onClose}>
      {expired ? (
        <p role="status">This code has expired. Close this and get a new one.</p>
      ) : (
        <div className={styles.invite}>
          <p>Scan this with the phone&apos;s camera, on the same Wi-Fi as this Mac.</p>
          <QrCode text={link} />
          <p>Or open {invite.address.replace("http://", "")} and enter</p>
          <p className={styles.code} aria-label={`Code ${[...invite.code].join(" ")}`}>
            {showCode(invite.code)}
          </p>
          <a className={`small ${styles.link}`} href={link} onClick={(e) => e.preventDefault()}>
            {link}
          </a>
          <p className="muted small">Works once, for {MINUTES} minutes. An app added to the Home Screen signs in on its own, so it needs its own code.</p>
        </div>
      )}
      <div className="dialog-actions">
        <Button onClick={onClose} data-autofocus>
          Done
        </Button>
      </div>
    </Dialog>
  );
}
