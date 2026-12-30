"use client";

import { MotionConfig } from "motion/react";
import { usePathname } from "next/navigation";
import { createPortal } from "react-dom";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { api, ApiError, messageOf, type Item, type Person, type SavedVote, type Votes } from "@/lib/api";
import { count, number } from "@/lib/format";
import { eachList, nameOf, reloadAll } from "@/lib/hooks";
import { CHOICES, ownVote, withChange } from "@/lib/media";
import { addMissed } from "@/lib/missed";
import { useSaid, useTop } from "@/lib/say";
import { forget, PATIENCE, taken, useAway } from "@/lib/taken";
import { deviceStorage, VoteQueue, type Stood } from "@/lib/votes";
import { CloseIcon } from "./Icons";
import { ErrorNote, Loading } from "./States";
import { Toast } from "./ui";

export type Session = { me: Person; owner: boolean; queue: VoteQueue; notify: (message: unknown) => void };

/** Fewer than this save faster than anyone could read about it. */
const MANY = 20;
/** When a page has loaded what it shows, in ms. What's only for later waits until then. */
const SETTLED = 3000;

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
    away: () => !!taken(),
    send: (id, change) => api<SavedVote>(`media/${id}/vote`, change, { timeout: 10000 }),
    sendMany: async (all) => {
      const { votes, split, mine, newer } = await api<{ votes: Record<string, Votes>; split: Record<string, SavedVote["split"]>; mine: Record<string, string>; newer: number[] }>("votes", { votes: all }, { timeout: 20000 });
      return Object.fromEntries(Object.entries(votes).map(([id, v]) => [id, { votes: v, mine: mine[id], split: split[id], newer: newer.includes(Number(id)) }]));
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
  queue.onSaved = (id, { votes, mine, split }) => {
    const seen = owner || votes[me.id] ? votes : {};
    change(id, (m) => {
      const same = !split || (m.decided?.tag === split.decided?.tag && m.stuck === split.stuck);
      return same && m.mine === mine && sameVotes(m.votes, seen) ? m : { ...m, votes: seen, mine, ...(split && m.decided !== undefined && { decided: split.decided, stuck: split.stuck }) };
    });
  };
  queue.onOther = (id, made) => change(id, (m) => (ownVote(m, me.id) === made.choice ? m : withChange(m, me.id, made, owner)));
  return queue;
}

/** What to say when an earlier decision stood. One message, however many choices came too late. */
export function tellStood(stood: Pick<Stood, "change" | "decided">[]) {
  if (stood.length > 1) return `${number(stood.length)} photos were already decided by someone else, so they stay as they were.`;
  const [{ change, decided }] = stood;
  if (!decided) return "A photo you chose for isn't there anymore.";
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
    api<Person>("me", undefined, { timeout: taken() ? PATIENCE : undefined }).then(
      (me) => {
        if (!current) return;
        // What someone else took along on this phone isn't theirs to see.
        if (taken() && taken()!.me !== me.id) void forget();
        queue = startQueue(me);
        queue.onRefused = (_, message) => {
          notify(`A choice wasn't saved. ${message}`);
          eachList((store) => void store.load());
        };
        queue.onStood = (stood) => {
          if (!stood.some((s) => s.late)) return notify(tellStood(stood));
          addMissed(me.id, stood);
          notify(`${count(stood.length, "choice", "choices")} from this phone ${stood.length === 1 ? "wasn't" : "weren't"} taken. The trip page says which.`);
        };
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

  // With the Mac back, first what was chosen here goes there, and then what changed there comes here.
  const away = useAway();
  const was = useRef(away);
  useEffect(() => {
    const back = was.current && !away;
    was.current = away;
    if (!signedIn || away || !taken()) return;
    const { me, queue } = signedIn;
    const timer = setTimeout(
      async () => {
        if (back) {
          await queue.flush();
          reloadAll();
        }
        void (await import("@/lib/take")).renew(me);
      },
      back ? 0 : SETTLED,
    );
    return () => clearTimeout(timer);
  }, [away, signedIn]);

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
  const away = useAway();
  return (
    <span className="save-status" role="status">
      {away ? (pending ? `${number(pending)} waiting for your Mac` : "Without your Mac") : failing ? "Not saved yet, retrying" : pending > MANY && `Saving ${number(pending)}`}
    </span>
  );
}
