"use client";

import { useLayoutEffect, useMemo, useRef, type ReactNode } from "react";
import type { Item, Source } from "@/lib/api";
import { count, number, shortDay } from "@/lib/format";
import { facetCounts, FLAG_ORDER, FLAGS, SHAPE_ORDER, SHAPES, showName, SHOWS, toggle, type Filter, type Viewer } from "@/lib/filter";
import { ORDERS, type Order } from "@/lib/media";
import { CloseIcon } from "./Icons";
import styles from "./FilterPanel.module.css";

type Props = {
  items: Item[];
  filter: Filter;
  viewer: Viewer;
  owner: boolean;
  sources: Source[];
  /** How many photos show with this filter. */
  found: number;
  change: (changes: (now: Filter) => Partial<Filter>) => void;
  /** Already the usual filter, so there's nothing to clear. */
  atRest: boolean;
  onClear: () => void;
  onClose: () => void;
};

/** Sits beside the photos, or below them on a phone, so the effect of each change shows at once. */
export function FilterPanel({ items, filter, viewer, owner, sources, found, change, atRest, onClear, onClose }: Props) {
  const ref = useRef<HTMLElement>(null);
  const counts = useMemo(() => facetCounts(items, filter, viewer), [items, filter, viewer]);
  const days = useMemo(() => [...counts.day.keys()].filter(Boolean).sort(), [counts]);

  useLayoutEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    ref.current?.focus({ preventScroll: true });
    return () => {
      if (opener?.isConnected && opener !== document.body) opener.focus({ preventScroll: true });
    };
  }, []);

  const option = (label: string, n: number, checked: boolean, onChange: () => void) => (
    <label key={label} className={styles.option}>
      <input type="checkbox" checked={checked} disabled={!n && !checked} onChange={onChange} />
      <span>{label}</span>
      <span className={styles.count}>{number(n)}</span>
    </label>
  );
  const kind = filter.type.length === 1 ? filter.type[0] : "item";

  return (
    <section
      ref={ref}
      className={styles.panel}
      aria-label="Filters"
      tabIndex={-1}
      onKeyDown={(e) => {
        if (e.key !== "Escape" && (e.key !== "f" || e.metaKey || e.ctrlKey)) return;
        e.preventDefault();
        e.stopPropagation();
        onClose();
      }}
    >
      <header className={styles.header}>
        <h2>Filters</h2>
        <button className="icon" onClick={onClose} aria-label="Close filters">
          <CloseIcon />
        </button>
      </header>
      <div className={styles.options}>
        <Facet name="Choice">{SHOWS.map((s) => option(showName(s), counts.choice.get(s) ?? 0, filter.choice.includes(s), () => change((f) => ({ choice: SHOWS.filter((o) => toggle(f.choice, s).includes(o)) }))))}</Facet>
        <Facet name="Type">
          {(["photo", "video"] as const).map((t) => option(t === "photo" ? "Photos" : "Videos", counts.type.get(t) ?? 0, filter.type.includes(t), () => change((f) => ({ type: toggle(f.type, t) }))))}
        </Facet>
        <Facet name="Shape">{SHAPE_ORDER.map((s) => option(SHAPES[s], counts.shape.get(s) ?? 0, filter.shape.includes(s), () => change((f) => ({ shape: toggle(f.shape, s) }))))}</Facet>
        <Facet name="Only show">
          {FLAG_ORDER.filter((flag) => (owner || flag !== "disagree") && (flag !== "broken" || filter.broken || counts.flags.broken > 0)).map((flag) => option(FLAGS[flag], counts.flags[flag], filter[flag], () => change((f) => ({ [flag]: !f[flag] }))))}
        </Facet>
        <Facet name="Day">{days.map((day) => option(shortDay(day, true), counts.day.get(day) ?? 0, filter.day.includes(day), () => change((f) => ({ day: toggle(f.day, day) }))))}</Facet>
        {sources.length > 1 && (
          <Facet name="Source">{sources.map((s) => option(s.label, counts.source.get(s.id) ?? 0, filter.source.includes(s.id), () => change((f) => ({ source: toggle(f.source, s.id) }))))}</Facet>
        )}
        <Facet name="Order">
          {(Object.keys(ORDERS) as Order[]).map((order) => (
            <label key={order} className={styles.option}>
              <input type="radio" name="order" checked={filter.order === order} onChange={() => change(() => ({ order }))} />
              <span>{ORDERS[order]}</span>
            </label>
          ))}
        </Facet>
      </div>
      <footer className={styles.footer}>
        <button className="text-button" onClick={onClear} disabled={atRest}>
          Clear filters
        </button>
        <button className="button primary" onClick={onClose}>
          {found ? `Show ${count(found, kind)}` : "Nothing matches"}
        </button>
      </footer>
    </section>
  );
}

const Facet = ({ name, children }: { name: string; children: ReactNode }) => (
  <fieldset className={styles.facet}>
    <legend>{name}</legend>
    <div>{children}</div>
  </fieldset>
);
