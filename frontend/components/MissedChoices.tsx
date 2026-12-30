"use client";

import { count } from "@/lib/format";
import { clearMissed, useMissed } from "@/lib/missed";
import { useSession } from "./App";
import { Button, Message } from "./ui";

/** Which choices made without the Mac weren't taken, and what's there instead. */
export function MissedChoices() {
  const { me } = useSession();
  const missed = useMissed(me.id);
  if (!missed.length) return null;
  return (
    <Message actions={<Button onClick={() => clearMissed(me.id)}>OK</Button>}>
      <p>
        <strong>
          {count(missed.length, "choice", "choices")} from this phone {missed.length === 1 ? "wasn't" : "weren't"} taken.
        </strong>{" "}
        Something newer was there, and that stays.
      </p>
      <details className="problems" open={missed.length < 4}>
        <summary>{missed.length === 1 ? "Which one" : "Which ones"}</summary>
        <ul>
          {missed.map(({ file, chose, why }, i) => (
            <li key={i}>
              {file}: {chose} on this phone, but {why}.
            </li>
          ))}
        </ul>
      </details>
    </Message>
  );
}
