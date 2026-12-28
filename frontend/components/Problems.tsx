"use client";

import type { Problem } from "@/lib/api";
import { count } from "@/lib/format";

export function Problems({ problems }: { problems: Problem[] }) {
  return (
    <details className="problems">
      <summary>{count(problems.length, "file")} had a problem</summary>
      <ul>
        {problems.map((p, i) => (
          <li key={i}>
            {p.file}: <span className="muted">{p.problem}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
