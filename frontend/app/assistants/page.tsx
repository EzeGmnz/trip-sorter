"use client";

import Link from "next/link";
import { useState } from "react";
import { useSession } from "@/components/App";
import { Confirm } from "@/components/Dialog";
import { Page } from "@/components/Page";
import { ErrorNote, Loading } from "@/components/States";
import { Button, Message, Segmented } from "@/components/ui";
import { api } from "@/lib/api";
import { describeChange, placeOf, PROGRAMS, type AssistantChange, type AssistantSettings, type Program, type Setup } from "@/lib/assistant";
import { arrival, count, number } from "@/lib/format";
import { useAction, useLoadWhenVisible, useStore } from "@/lib/hooks";
import { Store } from "@/lib/store";
import styles from "./assistants.module.css";

const store = new Store(() => api<AssistantSettings>("assistant"));
const BACK = { href: "/people", label: "people" };

/** Where the owner lets AI assistants in, decides how much they may do, and sees what they did. */
export default function AssistantsPage() {
  const { owner, notify } = useSession();
  const { data, error } = useStore(store);
  const { busy, run } = useAction();
  const [allowing, setAllowing] = useState(false);
  useLoadWhenVisible(store.load);

  if (!owner)
    return (
      <Page title="Assistants" back={BACK}>
        <p>Only the trip owner can let assistants in.</p>
      </Page>
    );

  const send = (body: object) =>
    run(async () => {
      const { left, ...now } = await api<AssistantSettings & { left?: number }>("assistant", body, { timeout: 120000 });
      store.set({ data: now });
      setAllowing(false);
      if (left) notify(`${count(left, "photo")} changed since, so ${left === 1 ? "it was" : "they were"} left alone.`);
    });

  return (
    <Page title="Assistants" back={BACK}>
      {!data && (error ? <ErrorNote error={error} retry={store.load} /> : <Loading label="Loading assistants" />)}
      {data && (
        <>
          <section className="stack" style={{ marginBottom: 24 }}>
            <p>
              {data.on
                ? "Assistants are on. They can look at your trips and suggest choices. Your own choices still decide."
                : "An AI assistant, like Claude or Devin, can look at your trips and suggest what to keep. Your own choices still decide."}
            </p>
            <Message>
              <h2>What leaves this Mac</h2>
              <p>The photos an assistant looks at go to the AI service it uses, as small copies. So do the names of files, trips and parts, and when photos were taken.</p>
              <p>It never gets exact places, the names of people found in photos, or your choice for a photo before it has suggested one.</p>
              <p className="muted small">This only limits what it does through Trip Sorter. An assistant that can run commands on this Mac, like Claude Code, may be able to open your files without it.</p>
            </Message>
            <Button kind={data.on ? "plain" : "primary"} big={!data.on} disabled={busy} onClick={() => void send({ action: data.on ? "off" : "on" })}>
              {data.on ? "Turn off" : "Turn on"}
            </Button>
          </section>

          {data.on && (
            <section className="section stack">
              <h2>Making changes</h2>
              <p>
                {data.changes
                  ? "They can also name and arrange parts, turn photos, start or stop imports, and make or undo the folders."
                  : "They can't change anything else in a trip. If you allow it, they can name and arrange parts, turn photos, start or stop imports, and make or undo the folders."}
              </p>
              <Button disabled={busy} onClick={() => (data.changes ? void send({ action: "changes", allowed: false }) : setAllowing(true))}>
                {data.changes ? "Stop changes" : "Allow changes"}
              </Button>
            </section>
          )}

          {data.on && (
            <section className="section">
              <h2>Connect an assistant</h2>
              {data.setup ? <Connect setup={data.setup} /> : <p className="muted">Assistants connect on the computer that runs Trip Sorter, and what they need isn&apos;t installed there.</p>}
            </section>
          )}

          {(data.on || data.log.length > 0) && <Log changes={data.log} older={data.older} busy={busy} undo={(change) => void send({ action: "undo", change })} />}
        </>
      )}
      {allowing && (
        <Confirm title="Let assistants change things?" confirm="Allow changes" busy={busy} onConfirm={() => void send({ action: "changes", allowed: true })} onClose={() => setAllowing(false)}>
          <p>They could do it by mistake, or because something they read told them to. Keep the setting in your assistant that asks you first.</p>
          <p>Changes to parts and imports can&apos;t be undone. Turned photos and the folders can.</p>
          <p className="muted">They can never empty the Trash, clear a camera, upload, sign in, or change people.</p>
        </Confirm>
      )}
    </Page>
  );
}

function Connect({ setup }: { setup: Setup }) {
  const { notify } = useSession();
  const [program, setProgram] = useState<Program>("code");
  const [copied, setCopied] = useState("");
  const { how, text } = PROGRAMS[program];
  const code = text(setup);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(code);
    } catch {
      // Browsers only allow it on this Mac's own address.
      notify("This browser can't copy from here. Select the text and copy it yourself.");
    }
  };
  return (
    <div className={styles.setup}>
      <Segmented label="Program" options={(Object.keys(PROGRAMS) as Program[]).map((value) => ({ value, label: PROGRAMS[value].name }))} value={program} onChange={setProgram} />
      <p>{how}</p>
      <pre tabIndex={0} aria-label={`Setup for ${PROGRAMS[program].name}`}>
        {code}
      </pre>
      <div className="actions">
        <Button onClick={() => void copy()}>{copied === code ? "Copied" : "Copy"}</Button>
      </div>
      <p className="muted small">Trip Sorter has to be running while the assistant uses it.</p>
    </div>
  );
}

function Log({ changes, older, busy, undo }: { changes: AssistantChange[]; older: number; busy: boolean; undo: (id: number) => void }) {
  return (
    <section className="section">
      <h2>What they changed</h2>
      {!changes.length && <p className="muted">Nothing yet.</p>}
      <ul className={`rows ${styles.log}`}>
        {changes.map((c) => (
          <li key={c.id}>
            <Link href={placeOf(c)}>
              {describeChange(c)}
              <span className="muted small">
                {c.trip.name}, {arrival(c.at)}
                {c.undone && ", undone"}
              </span>
            </Link>
            {c.can_undo && (
              <Button disabled={busy} onClick={() => undo(c.id)} aria-label={`Undo: ${describeChange(c)}`}>
                Undo
              </Button>
            )}
          </li>
        ))}
      </ul>
      {older > 0 && <p className="muted small">{number(older)} older changes aren&apos;t shown.</p>}
    </section>
  );
}
