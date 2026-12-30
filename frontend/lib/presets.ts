"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, messageOf, type Developed, type Item, type Look } from "./api";
import { tryUrl } from "./looks";

type Job = { id: number; file: string; look: number };
/** What a page needs to show photos with their Lightroom preset. */
export type Presets = {
  /** Photoshop put it on this one since the page asked. */ has: (item: Item, look: Look) => boolean;
  /** Ask for one that isn't there. */ want: (item: Item, look: Look) => void;
  /** Something had to be asked for. */ asked: boolean;
  /** How many are still coming. */ left: number;
  error: string;
  again: () => void;
};

const nameOf = (item: Item, look: Look) => tryUrl(item, look);

/**
 * Has Photoshop put presets on the photos a page shows, one after another. A page only asks for a picture that wasn't there, so what's on screen
 * comes first, and nothing is made that nobody looks at. It stops when Photoshop can't be used, and goes on past a photo that can't be read.
 */
export function usePresets(): Presets {
  const jobs = useRef(new Map<string, Job>());
  const failed = useRef(new Map<string, Job>());
  const running = useRef(false);
  const here = useRef(true);
  const [done, setDone] = useState<ReadonlySet<string>>(new Set());
  const [left, setLeft] = useState(0);
  const [error, setError] = useState("");
  const stuck = useRef(false);

  const run = useCallback(async () => {
    if (running.current) return;
    running.current = true;
    while (here.current && !stuck.current && jobs.current.size) {
      const [name, job] = jobs.current.entries().next().value!;
      try {
        await api<Developed>(`media/${job.id}/develop`, { look: job.look }, { timeout: 5 * 60_000 });
        if (here.current) setDone((all) => new Set(all).add(name));
      } catch (e) {
        const problem = messageOf(e);
        failed.current.set(name, job);
        // Only about this photo when it's named. Anything else would go wrong for the next one too.
        stuck.current = !problem.includes(job.file);
        if (here.current) setError(problem);
      }
      jobs.current.delete(name);
      // Nothing else is coming until someone tries again.
      if (here.current) setLeft(stuck.current ? 0 : jobs.current.size);
    }
    running.current = false;
  }, []);

  useEffect(() => {
    here.current = true;
    void run();
    return () => void (here.current = false);
  }, [run]);

  return useMemo(
    () => ({
      has: (item, look) => done.has(nameOf(item, look)),
      want: (item, look) => {
        const name = nameOf(item, look);
        if (jobs.current.has(name) || failed.current.has(name)) return;
        jobs.current.set(name, { id: item.id, file: item.file, look: look.id });
        if (!stuck.current) setLeft(jobs.current.size);
        void run();
      },
      asked: left > 0 || done.size > 0,
      left,
      error,
      again: () => {
        for (const [name, job] of failed.current) jobs.current.set(name, job);
        failed.current.clear();
        stuck.current = false;
        setError("");
        setLeft(jobs.current.size);
        void run();
      },
    }),
    [done, left, error, run],
  );
}
