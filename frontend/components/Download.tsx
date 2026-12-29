"use client";

import { useState } from "react";
import { api, fileUrl, type Item } from "@/lib/api";
import { useSession } from "./App";
import { pressed } from "./ChoiceBar";
import { Dialog } from "./Dialog";
import { CloseIcon, DownloadIcon } from "./Icons";
import { IconButton } from "./ui";
import styles from "./Download.module.css";

/** An iPhone has no way to save a download to Photos over plain HTTP, but it can save a picture it shows. iPads say they're Macs. */
const savesByHolding = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.userAgent.includes("Macintosh") && navigator.maxTouchPoints > 1);

/** Saves the photo on screen at full size. Nothing for a video. */
export function Download({ item }: { item: Item }) {
  const { notify } = useSession();
  const [busy, setBusy] = useState<number>();
  const [showing, setShowing] = useState<Item>();
  if (item.kind !== "photo" || item.error) return null;

  async function save() {
    const url = fileUrl(item, "download");
    setBusy(item.id);
    try {
      // The first full-size picture of a photo takes the Mac a moment, so this waits before anything opens.
      await api(`media/${item.id}/prepare`, undefined, { timeout: 60000 });
      if (savesByHolding()) return setShowing(item);
      const link = document.createElement("a");
      link.href = url;
      link.download = "";
      link.click();
    } catch (e) {
      notify(e);
    } finally {
      setBusy(undefined);
    }
  }

  return (
    <>
      <IconButton className={`over ${styles.button}`} aria-label={busy === item.id ? "Getting the full-size photo" : "Download photo"} aria-busy={busy === item.id} disabled={busy !== undefined} onClick={pressed(() => void save())}>
        {busy === item.id ? <span className={styles.wait} /> : <DownloadIcon />}
      </IconButton>
      {showing && <HoldToSave item={showing} onClose={() => setShowing(undefined)} />}
    </>
  );
}

function HoldToSave({ item, onClose }: { item: Item; onClose: () => void }) {
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading");
  return (
    <Dialog title="Save photo" onClose={onClose} full color={item.color}>
      <div className={styles.hold}>
        <header>
          <p role="status">{state === "ready" ? "Press and hold the photo, then tap Save to Photos." : state === "loading" ? "Loading the full-size photo" : "The photo didn't load. Close this and try again."}</p>
          <IconButton className="over" aria-label="Close" onClick={onClose}>
            <CloseIcon />
          </IconButton>
        </header>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={`${fileUrl(item, "download")}&show=1`} alt={item.file} data-ready={state === "ready" || undefined} onLoad={() => setState("ready")} onError={() => setState("failed")} />
      </div>
    </Dialog>
  );
}
