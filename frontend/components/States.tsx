"use client";

import type { ReactNode } from "react";
import type { ApiError } from "@/lib/api";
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
    <h2>{title}</h2>
    {children}
  </div>
);
