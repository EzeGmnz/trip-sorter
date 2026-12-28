"use client";

import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { api, ApiError, messageOf, type Person, type Votes } from "@/lib/api";
import { eachList } from "@/lib/hooks";
import { deviceStorage, VoteQueue } from "@/lib/votes";
import { CloseIcon } from "./Icons";
import { ErrorNote, Loading } from "./States";

export type Session = { me: Person; owner: boolean; queue: VoteQueue; notify: (message: unknown) => void };

const Context = createContext<Session | null>(null);

export function useSession() {
  const session = useContext(Context);
  if (!session) throw new Error("No session");
  return session;
}

function startQueue(me: Person) {
  const queue = new VoteQueue({
    person: me.id,
    storage: deviceStorage(),
    send: async (id, choice) => (await api<{ votes: Votes }>(`media/${id}/vote`, { choice }, { timeout: 10000 })).votes,
  });
  queue.onSaved = (id, votes) =>
    eachList((store) =>
      store.update((list) => ({
        ...list,
        media: list.media.map((m) => (m.id === id ? { ...m, votes: me.role === "owner" || votes[me.id] ? votes : {} } : m)),
      })),
    );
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
    document.addEventListener("visibilitychange", kick);
    return () => {
      current = false;
      queue?.stop();
      window.removeEventListener("online", kick);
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
  const { failing } = useSyncExternalStore(queue.subscribe, queue.state, queue.state);
  return (
    <span className="save-status" role="status">
      {failing && "Not saved yet, retrying"}
    </span>
  );
}
