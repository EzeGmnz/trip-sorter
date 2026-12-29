"use client";

import { useMemo } from "react";
import type { Item, Named, Source } from "@/lib/api";
import { applyFilter, facetCounts, filterParts, showName, SHOWS, type Filter, type Show, type Viewer } from "@/lib/filter";
import { number } from "@/lib/format";
import { pressed } from "./ChoiceBar";
import { CloseIcon } from "./Icons";
import styles from "./FilterBar.module.css";

type Props = { items: Item[]; filter: Filter; viewer: Viewer; change: (changes: (now: Filter) => Partial<Filter>) => void };

/** One tap to see a single choice. The filters can still combine several, and then none of these is on. */
export function ChoiceTabs({ items, filter, viewer, change }: Props) {
  const counts = useMemo(() => facetCounts(items, filter, viewer).choice, [items, filter, viewer]);
  const all = useMemo(() => applyFilter(items, { ...filter, choice: [] }, viewer).length, [items, filter, viewer]);
  const tab = (label: string, n: number, choice: Show[]) => {
    const on = filter.choice.join() === choice.join();
    return (
      <button key={label} data-choice={choice[0]} aria-pressed={on} disabled={!n && !on} onClick={pressed(() => change(() => ({ choice })))}>
        {label} <span>{number(n)}</span>
      </button>
    );
  };
  return (
    <div className={styles.tabs} role="group" aria-label="Choice">
      {tab("All", all, [])}
      {SHOWS.map((show) => tab(showName(show), counts.get(show) ?? 0, [show]))}
    </div>
  );
}

/** What else narrows the photos. Each part can be dropped on its own, or everything at once. */
export function FilterParts({ filter, sources, people, parts: places, change, onClear }: Pick<Props, "filter" | "change"> & { sources: Source[]; people: Named[]; parts: Named[]; onClear: () => void }) {
  const single = filter.choice.length === 1;
  const parts = filterParts(single ? { ...filter, choice: [] } : filter, sources, people, places);
  if (!parts.length) return null;
  return (
    <ul className={styles.parts} aria-label="Active filters">
      {parts.map(({ label, without }) => (
        <li key={label}>
          <button onClick={() => change(without)} aria-label={`Remove ${label}`}>
            <span>{label}</span>
            <CloseIcon />
          </button>
        </li>
      ))}
      {parts.length + Number(single) > 1 && (
        <li>
          <button className={styles.clear} onClick={onClear}>
            Clear filters
          </button>
        </li>
      )}
    </ul>
  );
}
