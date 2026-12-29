"use client";

import type { Problem } from "@/lib/api";
import { count } from "@/lib/format";

/** How many files a list of problems is about. */
export const howMany = (problems: Problem[] = []) => problems.reduce((sum, p) => sum + (p.more ?? 1), 0);

export function Problems({ problems }: { problems: Problem[] }) {
  return (
    <>
      <Files files={problems.filter((p) => !p.left)} what="had a problem" />
      <Files files={problems.filter((p) => p.left)} what="left out" left />
    </>
  );
}

function Files({ files, what, left }: { files: Problem[]; what: string; left?: boolean }) {
  if (!files.length) return null;
  return (
    <details className="problems" data-left={left}>
      <summary>
        {count(howMany(files), "file")} {what}
      </summary>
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
