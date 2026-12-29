"use client";

import Link from "next/link";
import type { ComponentType } from "react";
import { useSession } from "./App";
import { CardsIcon, FinishIcon, GridIcon, SimilarIcon, TripIcon } from "./Icons";
import styles from "./TripNav.module.css";

const PLACES: Record<"Trip" | "Similar" | "Sort" | "Grid" | "Finish", { path: string; Icon: ComponentType }> = {
  Trip: { path: "", Icon: TripIcon },
  Similar: { path: "/duplicates", Icon: SimilarIcon },
  Sort: { path: "/sort", Icon: CardsIcon },
  Grid: { path: "/grid", Icon: GridIcon },
  Finish: { path: "/finish", Icon: FinishIcon },
};
export type Place = keyof typeof PLACES;

/** The way around a trip: in reach of a thumb on a phone, and at the top on a Mac. Sorting and choosing between shots have the whole screen. */
export function TripNav({ trip, on }: { trip: number; on: Place }) {
  const { owner } = useSession();
  return (
    <nav className={styles.nav} aria-label="Around the trip">
      {(Object.keys(PLACES) as Place[])
        .filter((place) => owner || place !== "Finish")
        .map((place) => {
          const { path, Icon } = PLACES[place];
          return (
            <Link key={place} href={`/trips/${trip}${path}`} aria-current={place === on ? "page" : undefined}>
              <Icon />
              {place}
            </Link>
          );
        })}
    </nav>
  );
}
