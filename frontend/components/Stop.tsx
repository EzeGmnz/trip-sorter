import type { ReactNode } from "react";
import { CheckIcon } from "./Icons";
import styles from "./Stop.module.css";

/** One of the steps that finish a trip. Only the one that's on has the color of the trip, and one that's done has a green check. */
export const Stop = ({ title, state, children }: { title: string; state: "now" | "done" | "later"; children?: ReactNode }) => (
  <section className={styles.stop} data-state={state} data-ground={state === "now" ? undefined : "surface"}>
    <header>
      <h2 className="display">{title}</h2>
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

/** The button of a step. It stays in view while any of its step is. */
export const StopAction = ({ children }: { children: ReactNode }) => <div className={styles.action}>{children}</div>;
