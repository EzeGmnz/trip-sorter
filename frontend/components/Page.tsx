"use client";

import type { ReactNode } from "react";
import { toneStyle, type Color } from "@/lib/color";
import { useTitle } from "@/lib/hooks";
import { SaveStatus } from "./App";
import { BackIcon } from "./Icons";
import { TripNav, type Place } from "./TripNav";
import { IconLink } from "./ui";

type Props = {
  title: string;
  back?: { href: string; label: string };
  action?: ReactNode;
  wide?: boolean | "medium" | "full";
  /** Which of a trip's main pages this is. They have the way around at hand. */
  nav?: { trip: number; on: Place };
  /** The color of the trip, or of what the page is about. */
  color?: Color | null;
  children: ReactNode;
};

export function Page({ title, back, action, wide, nav, color, children }: Props) {
  useTitle(title || "Trip");
  return (
    <div className="ground" data-tone style={toneStyle(color)}>
      <main className={["page", typeof wide === "string" ? wide : wide && "wide", nav && "trip"].filter(Boolean).join(" ")}>
        <header className="page-header">
          {back && (
            <IconLink className="over" href={back.href} aria-label={`Back to ${back.label}`}>
              <BackIcon />
            </IconLink>
          )}
          <h1>{title}</h1>
          <SaveStatus />
          {action && <div className="panel">{action}</div>}
        </header>
        {children}
        {nav && <TripNav {...nav} />}
      </main>
    </div>
  );
}
