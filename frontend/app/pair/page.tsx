"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Button } from "@/components/ui";
import { api, messageOf } from "@/lib/api";
import { cleanCode, count } from "@/lib/format";
import { useTitle } from "@/lib/hooks";
import { allWaiting } from "@/lib/votes";
import styles from "./pair.module.css";

const unchanging = () => () => {};

export default function PairPage() {
  const [code, setCode] = useState("");
  useTitle("Connect");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const waiting = useSyncExternalStore(unchanging, allWaiting, () => 0);
  const sent = useRef(false);
  const input = useRef<HTMLInputElement>(null);

  async function pair(value: string) {
    if (sent.current) return;
    sent.current = true;
    setBusy(true);
    setError("");
    try {
      await api("pair", { code: value });
      window.location.replace("/");
    } catch (e) {
      sent.current = false;
      setBusy(false);
      setError(messageOf(e));
    }
  }

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const given = cleanCode(params.get("code") ?? "");
    if (!given) {
      // Keeps what was typed while the page was still loading.
      const early = cleanCode(input.current?.value ?? "");
      if (early) queueMicrotask(() => setCode(early));
      return;
    }
    window.history.replaceState(null, "", "/pair");
    // Runs after this effect, so the filled-in code shows while it's being checked.
    queueMicrotask(() => {
      setCode(given);
      // The start script always sends a code, but this browser is usually signed in already.
      if (params.has("keep"))
        api("me").then(
          () => window.location.replace("/"),
          () => void pair(given),
        );
      else void pair(given);
    });
  }, []);

  return (
    <main className={styles.pair}>
      <h1>Trip Sorter</h1>
      <p className="muted">Enter the code shown on the Mac to connect this device.</p>
      {waiting > 0 && (
        <p role="status">
          {count(waiting, "choice is", "choices are")} still on this device. {waiting === 1 ? "It goes" : "They go"} to the Mac once whoever made {waiting === 1 ? "it" : "them"} is connected again.
        </p>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (code.length === 8) void pair(code);
        }}
      >
        <label htmlFor="code">Code</label>
        <input
          ref={input}
          id="code"
          className={styles.code}
          value={code}
          onChange={(e) => {
            setCode(cleanCode(e.target.value));
            setError("");
          }}
          placeholder="XXXXXXXX"
          autoCapitalize="characters"
          autoComplete="one-time-code"
          autoCorrect="off"
          spellCheck={false}
          enterKeyHint="go"
          aria-invalid={!!error}
          aria-describedby="code-help"
          disabled={busy}
        />
        <p id="code-help" role={error ? "alert" : undefined} className={error ? styles.error : "muted small"}>
          {error || "8 letters and numbers. Codes work once, for 10 minutes."}
        </p>
        <Button kind="primary" big disabled={busy || code.length !== 8}>
          {busy ? "Connecting" : "Connect"}
        </Button>
      </form>
    </main>
  );
}
