"use client";

import { useState } from "react";
import { Dialog } from "@/components/Dialog";
import { Button } from "@/components/ui";
import type { Cloud } from "./Cloud";
import { Away, GoogleSteps, TurnOn } from "./GooglePicker";

type Props = { cloud: Cloud; busy: boolean; /** Someone is signing in on the Mac. */ waiting: boolean; onConnect: () => void; onSetUp: () => Promise<void>; onClose: () => void };

/** What comes before choosing a folder in Google Drive: setting it up once, and signing in. */
export function GoogleDrive({ cloud, busy, waiting, onConnect, onSetUp, onClose }: Props) {
  const { configured } = cloud.account;
  const [choosing, setChoosing] = useState(false);
  return (
    <Dialog title="Google Drive" onClose={onClose}>
      {!configured ? (
        <GoogleSteps api="drive" has="the folder" choosing={choosing} />
      ) : (
        <>
          <p>
            If you only used Google for photos so far, one step is missing. <TurnOn api="drive" />.
          </p>
          <p>Then sign in. Trip Sorter asks to see your files there, and can&apos;t change any of them.</p>
          {waiting && <p role="status">Finish signing in on your Mac, in the browser window that opened.</p>}
        </>
      )}
      <details className="problems" data-left>
        <summary>If Google shows a warning or signs you out</summary>
        <ul>
          <li>Google may say that it hasn&apos;t checked this app. That&apos;s because the app is your own and only you use it, so you can go on.</li>
          <li>
            If it says you have no access, sign in with the account that made the project. For an older project, add yourself as a test user on{" "}
            <Away href="https://console.cloud.google.com/auth/audience">Google&apos;s Audience page</Away>.
          </li>
          <li>An older project that&apos;s in testing signs you out every 7 days. Sign in again here, and the import goes on where it was. One made with the setup for personal use stays signed in.</li>
        </ul>
      </details>
      <div className="dialog-actions">
        <Button data-autofocus onClick={onClose}>
          Cancel
        </Button>
        {configured ? (
          <Button kind="primary" onClick={onConnect} disabled={busy || waiting}>
            Sign in to Google
          </Button>
        ) : (
          <Button
            kind="primary"
            disabled={busy || choosing}
            onClick={() => {
              setChoosing(true);
              void onSetUp().finally(() => setChoosing(false));
            }}
          >
            Choose the file
          </Button>
        )}
      </div>
    </Dialog>
  );
}
