"use client";

import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { api, ApiError, messageOf, type Item, type Person, type Votes } from "@/lib/api";
import { number } from "@/lib/format";
import { eachList } from "@/lib/hooks";
import { ownVote, withVote } from "@/lib/media";
import { deviceStorage, VoteQueue } from "@/lib/votes";
import { CloseIcon } from "./Icons";
import { ErrorNote, Loading } from "./States";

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
    send: async (id, choice) => (await api<{ votes: Votes }>(`media/${id}/vote`, { choice }, { timeout: 10000 })).votes,
    sendMany: async (votes) => (await api<{ votes: Record<string, Votes> }>("votes", { votes }, { timeout: 20000 })).votes,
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
  queue.onSaved = (id, votes) => {
    const seen = owner || votes[me.id] ? votes : {};
    change(id, (m) => (sameVotes(m.votes, seen) ? m : { ...m, votes: seen }));
  };
  queue.onOther = (id, choice) => change(id, (m) => (ownVote(m, me.id) === choice ? m : withVote(m, me.id, choice, owner)));
  return queue;
}

export function App({ children }: { children: ReactNode }) {
  const pairing = usePathname() === "/pair";
  const [signedIn, setSignedIn] = useState<{ me: Person; queue: VoteQueue }>();
  const [error, setError] = useState<ApiError>();
  const [attempt, setAttempt] = useState(0);
  const [notice, setNotice] = useState("");

  const notify = useCallback((message: unknown) => {
    setNotice(typeof message === "string" ? message : messageOf(message));
  }, []);

  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(""), 8000);
    return () => clearTimeout(timer);
  }, [notice]);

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
      {children}
      <div className="notice" role="alert">
        {notice && (
          <p>
            <span>{notice}</span>
            <button className="icon" onClick={() => setNotice("")} aria-label="Close message">
              <CloseIcon />
            </button>
          </p>
        )}
      </div>
    </Context>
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
