"use client";

import type { Problem } from "@/lib/api";
import { count } from "@/lib/format";

/** How many files a list of problems is about. */
export const howMany = (problems: Problem[] = []) => problems.reduce((sum, p) => sum + (p.more ?? 1), 0);

export function Problems({ problems }: { problems: Problem[] }) {
  return (
    <>
      <Files files={problems.filter((p) => !p.left)} title={(files) => `${files} had a problem`} />
      <Files files={problems.filter((p) => p.left)} title={(files) => `${files} left out`} left />
    </>
  );
}

/** A list of files and what's with each, closed until someone wants to know. */
export function Files({ files, title, left }: { files: Problem[]; title: (files: string) => string; left?: boolean }) {
  if (!files.length) return null;
  return (
    <details className="problems" data-left={left}>
      <summary>{title(count(howMany(files), "file"))}</summary>
      <ul>
        {files.map((p, i) => (
          <li key={i}>
            {p.file}: <span className="muted">{p.problem}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
