"use client";

import { useCallback, useEffect, useState } from "react";
import { ErrorNote } from "@/components/States";
import { Button } from "@/components/ui";
import { ApiError, api, type Device } from "@/lib/api";
import type { Start } from "./start";
import styles from "./add.module.css";

/** Looks for something plugged into the Mac as soon as it shows. */
export function Cable({ phone, busy, start }: { phone?: boolean; busy: boolean; start: Start }) {
  const [devices, setDevices] = useState<Device[]>();
  const [error, setError] = useState<ApiError>();
  const [attempt, setAttempt] = useState(0);
  const again = useCallback(() => {
    setDevices(undefined);
    setError(undefined);
    setAttempt((n) => n + 1);
  }, []);
  useEffect(() => {
    let current = true;
    api<{ devices: Device[] }>("connected").then(
      (found) => current && setDevices(found.devices),
      (e) => current && setError(e),
    );
    return () => {
      current = false;
    };
  }, [attempt]);

  return (
    <>
      <p>{phone ? "Unlock the phone and plug it into the Mac. If it asks, tap Trust. On an Android phone, tap the USB notification and choose PTP or Transfer photos." : "Plug the camera or card into the Mac, and turn the camera on. Files are copied into this trip and checked."}</p>
      <div role="status" className={styles.found}>
        {!devices && !error && <p className="muted">Looking. This takes a few seconds.</p>}
        {devices?.length === 0 && <p>Nothing found. Check the cable, {phone ? "unlock the phone" : "turn the camera on"}, then look again.</p>}
      </div>
      {error && <ErrorNote error={error} retry={again} />}
      {!!devices?.length && (
        <ul className={`rows ${styles.wide}`}>
          {devices.map((d) => (
            <li key={d.id}>
              <span>
                {d.name}
                {d.locked && (
                  <>
                    <br />
                    <span className="muted small">Locked. Unlock it, tap Trust, then look again.</span>
                  </>
                )}
              </span>
              <Button kind="primary" disabled={busy || d.locked} onClick={() => start({ kind: d.kind, location: d.id, label: d.name })} aria-label={`Import from ${d.name}`}>
                Import
              </Button>
            </li>
          ))}
        </ul>
      )}
      {devices && <Button onClick={again}>Look again</Button>}
    </>
  );
}
