"use client";

import { MotionConfig } from "motion/react";
import { usePathname } from "next/navigation";
import { createPortal } from "react-dom";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { api, ApiError, messageOf, type Item, type Person, type SavedVote, type Votes } from "@/lib/api";
import { number } from "@/lib/format";
import { eachList, nameOf } from "@/lib/hooks";
import { CHOICES, ownVote, withChange } from "@/lib/media";
import { useSaid, useTop } from "@/lib/say";
import { deviceStorage, VoteQueue, type Stood } from "@/lib/votes";
import { CloseIcon } from "./Icons";
import { ErrorNote, Loading } from "./States";
import { Toast } from "./ui";

export type Session = { me: Person; owner: boolean; queue: VoteQueue; notify: (message: unknown) => void };

/** Fewer than this save faster than anyone could read about it. */
const MANY = 20;

const Context = createContext<Session | null>(null);

export function useSession() {
  const session = useContext(Context);
  if (!session) throw new Error("No session");
  return session;
}

const sameVotes = (a: Votes, b: Votes) => Object.keys(a).length === Object.keys(b).length && Object.keys(a).every((person) => a[person] === b[person]);

function startQueue(me: Person) {
  const queue = new VoteQueue({
    person: me.id,
    storage: deviceStorage(),
    send: (id, change) => api<SavedVote>(`media/${id}/vote`, change, { timeout: 10000 }),
    sendMany: async (all) => {
      const { votes, split = {} } = await api<{ votes: Record<string, Votes>; split?: Record<string, SavedVote["split"]> }>("votes", { votes: all }, { timeout: 20000 });
      return Object.fromEntries(Object.entries(votes).map(([id, v]) => [id, { votes: v, split: split[id] }]));
    },
  });
  const owner = me.role === "owner";
  const change = (id: number, next: (item: Item) => Item) =>
    eachList((store) =>
      store.update((list) => {
        const at = list.media.findIndex((m) => m.id === id);
        if (at < 0) return list;
        const item = next(list.media[at]);
        return item === list.media[at] ? list : { ...list, media: list.media.with(at, item) };
      }),
    );
  queue.onSaved = (id, { votes, split }) => {
    const seen = owner || votes[me.id] ? votes : {};
    change(id, (m) => {
      const same = !split || (m.decided?.tag === split.decided?.tag && m.stuck === split.stuck);
      return same && sameVotes(m.votes, seen) ? m : { ...m, votes: seen, ...(split && m.decided !== undefined && { decided: split.decided, stuck: split.stuck }) };
    });
  };
  queue.onOther = (id, made) => change(id, (m) => (ownVote(m, me.id) === made.choice ? m : withChange(m, me.id, made, owner)));
  return queue;
}

/** What to say when an earlier decision stood. One message, however many choices came too late. */
export function tellStood(stood: Stood[]) {
  if (stood.length > 1) return `${number(stood.length)} photos were already decided by someone else, so they stay as they were.`;
  const [{ change, decided }] = stood;
  const who = nameOf(decided.by);
  const what = CHOICES[decided.choice].label;
  return change.undo ? `${who} chose ${what} for that one, so it stays.` : `${who} had already chosen ${what} for that one, so it stays.`;
}

export function App({ children }: { children: ReactNode }) {
  const path = usePathname();
  // Neither needs someone who's signed in.
  const pairing = path === "/pair" || path === "/send";
  const [signedIn, setSignedIn] = useState<{ me: Person; queue: VoteQueue }>();
  const [error, setError] = useState<ApiError>();
  const [attempt, setAttempt] = useState(0);
  const [notice, setNotice] = useState("");

  const notify = useCallback((message: unknown) => {
    setNotice(typeof message === "string" ? message : messageOf(message));
  }, []);

  useEffect(() => {
    if (pairing) return;
    let queue: VoteQueue | undefined;
    let current = true;
    const kick = () => {
      if (!document.hidden) queue?.kick();
    };
    const otherTab = (e: StorageEvent) => queue?.otherTab(e.key, e.newValue);
    api<Person>("me").then(
      (me) => {
        if (!current) return;
        queue = startQueue(me);
        queue.onRefused = (_, message) => {
          notify(`A choice wasn't saved. ${message}`);
          eachList((store) => void store.load());
        };
        queue.onStood = (stood) => notify(tellStood(stood));
        queue.kick();
        setError(undefined);
        setSignedIn({ me, queue });
      },
      (e) => current && setError(e),
    );
    window.addEventListener("online", kick);
    window.addEventListener("storage", otherTab);
    document.addEventListener("visibilitychange", kick);
    return () => {
      current = false;
      queue?.stop();
      window.removeEventListener("online", kick);
      window.removeEventListener("storage", otherTab);
      document.removeEventListener("visibilitychange", kick);
    };
  }, [pairing, attempt, notify]);

  const session = useMemo(() => signedIn && { ...signedIn, owner: signedIn.me.role === "owner", notify }, [signedIn, notify]);

  if (pairing) return children;
  if (!session) {
    if (error && error.status !== 401) return <ErrorNote error={error} retry={() => setAttempt(attempt + 1)} />;
    return <Loading />;
  }
  return (
    <Context value={session}>
      <MotionConfig reducedMotion="user">
        {children}
        <Messages notice={notice} onClose={() => setNotice("")} />
      </MotionConfig>
    </Context>
  );
}

/** Over everything, also an open dialog, or nobody would see what went wrong in it. */
function Messages({ notice, onClose }: { notice: string; onClose: () => void }) {
  const said = useSaid();
  return createPortal(
    <>
      <Toast text={notice} onClose={onClose} close={<CloseIcon />} />
      <p className="visually-hidden" role="status" data-testid="said">
        {said}
      </p>
    </>,
    useTop(),
  );
}

export function SaveStatus() {
  const { queue } = useSession();
  const { failing, pending } = useSyncExternalStore(queue.subscribe, queue.state, queue.state);
  return (
    <span className="save-status" role="status">
      {failing ? "Not saved yet, retrying" : pending > MANY && `Saving ${number(pending)}`}
    </span>
  );
}
