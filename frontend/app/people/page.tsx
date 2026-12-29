"use client";

import { useEffect, useState } from "react";
import { useSession } from "@/components/App";
import { Confirm, Dialog } from "@/components/Dialog";
import { Page } from "@/components/Page";
import { QrCode } from "@/components/QrCode";
import { ErrorNote, Loading } from "@/components/States";
import { Button, ButtonLink } from "@/components/ui";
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

  const connect = (who: string) =>
    run(async () => {
      setInvite(await api<Invite>("people", { name: who }));
      setName("");
      await store.load();
    });

  return (
    <Page title="People" back={{ href: "/", label: "trips" }}>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) void connect(name.trim());
        }}
      >
        <label className="field">
          Add a person
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Their name" maxLength={60} autoComplete="off" />
        </label>
        <Button kind="primary" disabled={busy || !name.trim()}>
          Get a code
        </Button>
      </form>

      <section className="section" style={{ marginTop: 24 }}>
        <h2>Who can sort</h2>
        {!data && (error ? <ErrorNote error={error} retry={store.load} /> : <Loading label="Loading people" />)}
        <ul className="rows">
          {data?.people.map((p) => (
            <li key={p.id} className={styles.person}>
              <span>
                <strong>{p.name}</strong> {p.id === me.id && <span className="muted">(you)</span>}
                <br />
                <span className="muted small">{p.devices ? count(p.devices, "device") : "Not connected yet"}</span>
              </span>
              <span className="actions">
                <Button disabled={busy} onClick={() => void connect(p.name)} aria-label={`Connect a device for ${p.name}`}>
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
        <p className="muted small">You both sort on your own. Other people see your choice for a photo only after making theirs.</p>
      </section>

      <section className="section stack">
        <h2>AI assistants</h2>
        <p>Let Claude, Devin or another assistant look at your trips and suggest choices.</p>
        <ButtonLink href="/assistants">Assistants</ButtonLink>
      </section>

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
