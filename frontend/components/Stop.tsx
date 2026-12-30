import { useEffect, useRef, type ReactNode } from "react";
import { landSoon, was } from "@/lib/focus";
import { CheckIcon } from "./Icons";
import { Landing } from "./States";
import styles from "./Stop.module.css";

/** One of the steps that finish a trip. Only the one that's on has the color of the trip, and one that's done has a green check. */
export const Stop = ({ title, state, here, children }: { title: string; state: "now" | "done" | "later"; /** Brings the page to this step, once. */ here?: boolean; children?: ReactNode }) => {
  const ref = useRef<HTMLElement>(null);
  // Its buttons come and go with the task they start. Someone who was on one goes on from this step, and not from the top of the page.
  useEffect(() => landSoon(() => (was(ref.current) ? ref.current?.querySelector("h2") : null)));
  useEffect(() => {
    if (here) ref.current?.scrollIntoView({ block: "start" });
  }, [here]);
  return (
    <section ref={ref} className={styles.stop} data-state={state} data-ground={state === "now" ? undefined : "surface"}>
      <header>
        <Landing className="display">{title}</Landing>
        {state === "done" && (
          <span>
            <CheckIcon />
            <span className="visually-hidden">Done</span>
          </span>
        )}
      </header>
      {children && <div className={styles.inside}>{children}</div>}
    </section>
  );
};

/** The button of a step. It stays in view while any of its step is. */
export const StopAction = ({ children }: { children: ReactNode }) => <div className={styles.action}>{children}</div>;
