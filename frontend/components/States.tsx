"use client";

import { useLayoutEffect, useRef, type ReactNode } from "react";
import type { ApiError } from "@/lib/api";
import { land } from "@/lib/focus";
import { Button } from "./ui";

export const Loading = ({ label = "Loading" }: { label?: string }) => (
  <div className="state" role="status">
    <p className="loading">{label}</p>
  </div>
);

export const ErrorNote = ({ error, retry }: { error: ApiError; retry: () => void }) => (
  <div className="state" role="alert">
    <p>{error.message}</p>
    <Button onClick={retry}>Try again</Button>
  </div>
);

export const Empty = ({ title, children }: { title: string; children?: ReactNode }) => (
  <div className="state">
    <Landing>{title}</Landing>
    {children}
  </div>
);

/** A title that comes or changes in place of what someone was working on. If that had the keyboard, it goes on from here. */
export function Landing({ className, children }: { className?: string; children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => land(ref.current), [children]);
  return (
    <h2 ref={ref} className={className}>
      {children}
    </h2>
  );
}
