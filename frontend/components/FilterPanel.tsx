"use client";

import { useMemo, type ReactNode } from "react";
import type { Item, Named, Source } from "@/lib/api";
import { count, number, shortDay } from "@/lib/format";
import { facetCounts, FLAGS, NO_PART, NO_PART_NAME, ordersOf, PLAIN_FLAGS, reviewFlags, SHAPE_ORDER, SHAPES, showName, SHOWS, toggle, type Filter, type Viewer } from "@/lib/filter";
import { ORDERS } from "@/lib/media";
import { CloseIcon } from "./Icons";
import { Button, Sheet } from "./ui";
import styles from "./FilterPanel.module.css";

type Props = {
  items: Item[];
  filter: Filter;
  viewer: Viewer;
  split: boolean;
  sources: Source[];
  people: Named[];
  /** Places and activities of the trip. */
  parts: Named[];
  collections: Named[];
  /** How many photos show with this filter. */
  found: number;
  change: (changes: (now: Filter) => Partial<Filter>) => void;
  /** Already the usual filter, so there's nothing to clear. */
  atRest: boolean;
  onClear: () => void;
  onClose: () => void;
  /** More to set, like how large the photos are. */
  children?: ReactNode;
};

export function FilterPanel({ items, filter, viewer, split, sources, people, parts, collections, found, change, atRest, onClear, onClose, children }: Props) {
  const counts = useMemo(() => facetCounts(items, filter, viewer), [items, filter, viewer]);
  const days = useMemo(() => [...counts.day.keys()].filter(Boolean).sort(), [counts]);

  const option = (label: string, n: number, checked: boolean, onChange: () => void) => (
    <label key={label} className={styles.option}>
      <input type="checkbox" checked={checked} disabled={!n && !checked} onChange={onChange} />
      <span>{label}</span>
      <span className={styles.count}>{number(n)}</span>
    </label>
  );
  const flagOption = (flag: keyof typeof FLAGS) => option(FLAGS[flag], counts.flags[flag], filter[flag], () => change((f) => ({ [flag]: !f[flag] })));
  const several = reviewFlags(split).some((flag) => filter[flag] || counts.flags[flag] > 0);
  const kind = filter.type.length === 1 ? filter.type[0] : "item";

  return (
    <Sheet
      title="Filters"
      close={<CloseIcon />}
      onClose={onClose}
      onKeyDown={(e) => {
        if (e.key !== "Escape" && (e.key !== "f" || e.metaKey || e.ctrlKey)) return;
        e.preventDefault();
        e.stopPropagation();
        onClose();
      }}
    >
      <div className={styles.options}>
        <Facet name="Choice">{SHOWS.map((s) => option(showName(s), counts.choice.get(s) ?? 0, filter.choice.includes(s), () => change((f) => ({ choice: SHOWS.filter((o) => toggle(f.choice, s).includes(o)) }))))}</Facet>
        {parts.length > 0 && (
          <Facet name="Part of the trip">
            {[...parts, { id: NO_PART, name: NO_PART_NAME }].map((p) => option(p.name, counts.part.get(p.id) ?? 0, filter.part.includes(p.id), () => change((f) => ({ part: toggle(f.part, p.id) }))))}
          </Facet>
        )}
        {collections.length > 0 && <Facet name="Collection">{collections.map((c) => option(c.name, counts.set.get(c.id) ?? 0, filter.set.includes(c.id), () => change((f) => ({ set: toggle(f.set, c.id) }))))}</Facet>}
        <Facet name="Type">{(["photo", "video"] as const).map((t) => option(t === "photo" ? "Photos" : "Videos", counts.type.get(t) ?? 0, filter.type.includes(t), () => change((f) => ({ type: toggle(f.type, t) }))))}</Facet>
        <Facet name="Shape">{SHAPE_ORDER.map((s) => option(SHAPES[s], counts.shape.get(s) ?? 0, filter.shape.includes(s), () => change((f) => ({ shape: toggle(f.shape, s) }))))}</Facet>
        <Facet name="Only show">{PLAIN_FLAGS.filter((flag) => flag !== "broken" || filter.broken || counts.flags.broken > 0).map(flagOption)}</Facet>
        {several && <Facet name="Each other's choices">{reviewFlags(split).map(flagOption)}</Facet>}
        {people.length > 0 && (
          <Facet name="Who's in it" about="People seen from behind or far away aren't found.">
            {people.map((p) => option(p.name, counts.who.get(p.id) ?? 0, filter.who.includes(p.id), () => change((f) => ({ who: toggle(f.who, p.id) }))))}
          </Facet>
        )}
        <Facet name="Day">{days.map((day) => option(shortDay(day, true), counts.day.get(day) ?? 0, filter.day.includes(day), () => change((f) => ({ day: toggle(f.day, day) }))))}</Facet>
        {sources.length > 1 && <Facet name="Source">{sources.map((s) => option(s.label, counts.source.get(s.id) ?? 0, filter.source.includes(s.id), () => change((f) => ({ source: toggle(f.source, s.id) }))))}</Facet>}
        <Facet name="Order">
          {ordersOf(filter.find).map((order) => (
            <label key={order} className={styles.option}>
              <input type="radio" name="order" checked={filter.order === order} onChange={() => change(() => ({ order }))} />
              <span>{ORDERS[order]}</span>
            </label>
          ))}
        </Facet>
        {children}
      </div>
      <footer className={styles.footer}>
        <p className="visually-hidden" role="status">
          {found ? count(found, kind) : "Nothing matches"}
        </p>
        <Button kind="text" onClick={onClear} disabled={atRest}>
          Clear filters
        </Button>
        <Button kind="primary" onClick={onClose}>
          {found ? `Show ${count(found, kind)}` : "Nothing matches"}
        </Button>
      </footer>
    </Sheet>
  );
}

export const Facet = ({ name, about, children }: { name: string; about?: string; children: ReactNode }) => (
  <fieldset className={styles.facet}>
    <legend>{name}</legend>
    <div>{children}</div>
    {about && <p className="muted small">{about}</p>}
  </fieldset>
);
