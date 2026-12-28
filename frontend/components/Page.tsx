"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { SaveStatus } from "./App";
import { BackIcon } from "./Icons";

type Props = { title: string; back?: { href: string; label: string }; action?: ReactNode; wide?: boolean | "medium"; children: ReactNode };

export function Page({ title, back, action, wide, children }: Props) {
  return (
    <main className={wide === "medium" ? "page medium" : wide ? "page wide" : "page"}>
      <header className="page-header">
        {back && (
          <Link className="icon" href={back.href} aria-label={`Back to ${back.label}`}>
            <BackIcon />
          </Link>
        )}
        <h1>{title}</h1>
        <SaveStatus />
        {action}
      </header>
      {children}
    </main>
  );
}
