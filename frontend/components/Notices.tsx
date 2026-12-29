"use client";

import { api, type Notice, type Trip } from "@/lib/api";
import { count } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import { Button, Message } from "./ui";

/** How many files are named before the rest is only counted. */
const NAMED = 3;

/** What the owner has to hear although nobody was looking, like what was found after the app closed halfway. It stays until they press OK. */
export function Notices({ trip, reload }: { trip: Trip; reload: () => Promise<unknown> }) {
  const { busy, run } = useAction();
  const { notices } = trip;
  if (!notices.length) return null;
  const about = [...new Set(notices.map((n) => n.problem))].map((problem) => ({ problem, files: notices.filter((n) => n.problem === problem) }));
  const seen = () =>
    run(async () => {
      await api(`trips/${trip.id}/notices`, { seen: [...new Set(notices.map((n) => n.id))] });
      await reload();
    });
  return (
    <Message
      role="status"
      actions={
        <Button onClick={() => void seen()} disabled={busy}>
          OK
        </Button>
      }
    >
      {about.map(({ problem, files }) => (
        <p key={problem}>
          <strong style={{ overflowWrap: "anywhere" }}>{named(files)}:</strong> <span style={{ overflowWrap: "anywhere" }}>{problem}.</span>
        </p>
      ))}
    </Message>
  );
}

const named = (files: Notice[]) => {
  const first = files.slice(0, NAMED).map((f) => f.file);
  const more = files.length - first.length;
  return [first.join(", "), more > 0 && `and ${count(more, "more", "more")}`].filter(Boolean).join(" ");
};
