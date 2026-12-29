import type { ComponentProps, ReactNode } from "react";
import { NextIcon } from "@/components/Icons";
import styles from "./add.module.css";

/** One place photos can come from, or one folder in it. */
export const Row = ({ title, children, ...props }: { title: string; children?: ReactNode } & ComponentProps<"button">) => (
  <li>
    <button className={styles.row} {...props}>
      <span>
        <strong>{title}</strong>
        {children && <span className="muted small">{children}</span>}
      </span>
      <NextIcon />
    </button>
  </li>
);
