"use client";

import Link from "next/link";
import { useMemo, type CSSProperties } from "react";
import type { Choice, Item, Named, Source } from "@/lib/api";
import { applyFilter, facetCounts, filterParts, showName, SHOWS, type Filter, type Show, type Viewer } from "@/lib/filter";
import { number } from "@/lib/format";
import type { Counts } from "@/lib/media";
import { pressed } from "./ChoiceBar";
import { ChoiceIcon, CloseIcon } from "./Icons";
import styles from "./FilterBar.module.css";

type Props = { items: Item[]; filter: Filter; viewer: Viewer; change: (changes: (now: Filter) => Partial<Filter>) => void };

const isChoice = (show?: Show): show is Choice => !!show && show !== "todo";

/** How wide a number is in its own size, with the icon next to it. The longest one decides how large all of them can be. */
const widthOf = (n: number, icon: boolean) => [...number(n)].reduce((sum, sign) => sum + (/\d/.test(sign) ? 0.65 : 0.3), icon ? 1.1 : 0);
const roomFor = (all: [n: number, show?: Show][]) => ({ "--of": all.length, "--widest": Math.max(...all.map(([n, show]) => widthOf(n, isChoice(show)))) }) as CSSProperties;

const Tally = ({ label, n, show }: { label: string; n: number; show?: Show }) => (
  <>
    <span>{label}</span>{" "}
    <strong>
      {isChoice(show) && <ChoiceIcon choice={show} />}
      {number(n)}
    </strong>
  </>
);

/** One tap to see a single choice, and another to see everything again. The filters can still combine several, and then none of these is on. */
export function ChoiceTabs({ items, filter, viewer, change }: Props) {
  const counts = useMemo(() => facetCounts(items, filter, viewer).choice, [items, filter, viewer]);
  const all = useMemo(() => applyFilter(items, { ...filter, choice: [] }, viewer).length, [items, filter, viewer]);
  const tabs: [n: number, show?: Show][] = [[all], ...SHOWS.map((show): [number, Show] => [counts.get(show) ?? 0, show])];
  return (
    <div className={styles.tabs} role="group" aria-label="Choice" style={roomFor(tabs)}>
      {tabs.map(([n, show]) => {
        const choice = show ? [show] : [];
        const on = filter.choice.join() === choice.join();
        return (
          <button key={show ?? "all"} data-choice={show} aria-pressed={on} disabled={!n && !on} onClick={pressed(() => change(() => ({ choice: on ? [] : choice })))}>
            <Tally label={show ? showName(show) : "All"} n={n} show={show} />
          </button>
        );
      })}
    </div>
  );
}

/** How many of each choice there are, each leading to them in the grid. */
export function ChoiceLinks({ counts, href }: { counts: Counts; href: string }) {
  const shown = SHOWS.filter((show) => counts[show] > 0);
  return (
    <nav className={styles.tabs} aria-label="Your choices" style={roomFor(shown.map((show) => [counts[show], show]))}>
      {shown.map((show) => (
        <Link key={show} data-choice={show} href={`${href}?choice=${show}`}>
          <Tally label={showName(show)} n={counts[show]} show={show} />
        </Link>
      ))}
    </nav>
  );
}

/** What else narrows the photos. Each part can be dropped on its own, or everything at once. */
export function FilterParts({ filter, sources, people, parts: places, collections, change, onClear }: Pick<Props, "filter" | "change"> & { sources: Source[]; people: Named[]; parts: Named[]; collections: Named[]; onClear: () => void }) {
  const single = filter.choice.length === 1;
  const parts = filterParts(single ? { ...filter, choice: [] } : filter, sources, people, places, collections);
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
