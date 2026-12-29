"use client";

import type { ReactNode } from "react";
import { SaveStatus } from "./App";
import { BackIcon } from "./Icons";
import { TripNav, type Place } from "./TripNav";
import { IconLink } from "./ui";

type Props = {
  title: string;
  back?: { href: string; label: string };
  action?: ReactNode;
  wide?: boolean | "medium";
  /** Which of a trip's main pages this is. They have the way around at hand, and controls that float. */
  nav?: { trip: number; on: Place };
  /** A photo behind the top of the page. The page then shows the title itself. */
  cover?: ReactNode;
  children: ReactNode;
};

export function Page({ title, back, action, wide, nav, cover, children }: Props) {
  return (
    <main className={["page", wide === "medium" ? "medium" : wide && "wide", nav && "trip", cover && "covered"].filter(Boolean).join(" ")}>
      <header className="page-header">
        {back && (
          <IconLink className={nav && "glass"} href={back.href} aria-label={`Back to ${back.label}`}>
            <BackIcon />
          </IconLink>
        )}
        {!cover && <h1 className={nav && "glass pill"}>{title}</h1>}
        <SaveStatus />
        {action}
      </header>
      {cover}
      {children}
      {nav && <TripNav {...nav} />}
    </main>
  );
}
