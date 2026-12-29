"use client";

import Link from "next/link";
import { useMemo } from "react";
import type { Item, Person } from "@/lib/api";
import { EVERYTHING, filterQuery, FLAGS, inReview, reviewFlags, TO_SORT, type ReviewFlag } from "@/lib/filter";
import { number } from "@/lib/format";
import styles from "./ReviewLists.module.css";

/** Where one review list opens, in Sort or in the grid. */
export function reviewLink(trip: number, page: "sort" | "grid", flag: ReviewFlag) {
  const usual = page === "sort" ? TO_SORT : EVERYTHING;
  return `/trips/${trip}/${page}?${filterQuery({ ...EVERYTHING, [flag]: true }, usual)}`;
}

/** Each other's choices, a list at a time. With two people, the lists use their names. */
export function ReviewLists({ trip, items, me, split, people }: { trip: number; items: Item[]; me: number; split: boolean; people: Person[] }) {
  const lists = useMemo(() => reviewFlags(split).map((flag) => ({ flag, count: items.filter((m) => inReview(flag, m, me)).length })), [items, me, split]);
  const others = people.filter((p) => p.id !== me);
  if (!others.length) return null;
  const them = others.length === 1 ? others[0].name : "Someone else";
  const names: Partial<Record<ReviewFlag, string>> = {
    theypicked: `${them} picked, I didn't`,
    ipicked: `I picked, ${others.length === 1 ? them : "someone else"} didn't`,
    notsure: split ? "Not sure, still to decide" : "Not sure",
    theirno: `Rejected by ${others.length === 1 ? them : "someone else"}`,
  };
  const shown = lists.filter((l) => l.count > 0);
  return (
    <section className={styles.review} aria-labelledby="review">
      <h2 id="review" className="display">
        Each other&apos;s choices
      </h2>
      {!shown.length && <p className="muted small">{split ? "What the other person rejects shows up here, so you can look at it too." : "Photos you've both chosen for show up here, so you can compare."}</p>}
      <ul className="list">
        {shown.map(({ flag, count }) => (
          <li key={flag}>
            <Link href={reviewLink(trip, "sort", flag)}>
              {names[flag] ?? FLAGS[flag]} <span>{number(count)}</span>
            </Link>
            <Link href={reviewLink(trip, "grid", flag)} aria-label={`${names[flag] ?? FLAGS[flag]}, in the grid`}>
              Grid
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
