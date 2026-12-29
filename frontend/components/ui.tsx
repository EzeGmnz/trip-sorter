"use client";

import Link from "next/link";
import { AnimatePresence, motion, useDragControls, useIsPresent } from "motion/react";
import { useEffect, useEffectEvent, useId, useLayoutEffect, useRef, useState, type ComponentProps, type KeyboardEvent, type ReactNode } from "react";
import { GLIDE, SNAP } from "@/lib/motion";
import styles from "./ui.module.css";

type Look = { kind?: "plain" | "primary" | "danger" | "text"; /** As wide as there's room, for the one thing to do next. */ big?: boolean };

const lookOf = ({ kind = "plain", big }: Look, extra?: string) => [kind === "text" ? "text-button" : "button", kind !== "text" && kind !== "plain" && kind, big && "big", extra].filter(Boolean).join(" ");

export const Button = ({ kind, big, className, ...props }: ComponentProps<"button"> & Look) => <button className={lookOf({ kind, big }, className)} {...props} />;
export const ButtonLink = ({ kind, big, className, ...props }: ComponentProps<typeof Link> & Look) => <Link className={lookOf({ kind, big }, className)} {...props} />;

/** The one thing to do next. `left` is how much of it there is. */
export const NextLink = ({ left, children, ...props }: ComponentProps<typeof Link> & { left?: string }) => (
  <ButtonLink kind="primary" big className="next" {...props}>
    {children}
    {left && <small>{left}</small>}
  </ButtonLink>
);

type Named = { "aria-label": string };
export const IconButton = ({ className, ...props }: ComponentProps<"button"> & Named) => <button className={className ? `icon ${className}` : "icon"} {...props} />;
export const IconLink = ({ className, ...props }: ComponentProps<typeof Link> & Named) => <Link className={className ? `icon ${className}` : "icon"} {...props} />;

type SegmentedProps<T extends string> = { label: string; options: { value: T; label: string }[]; value: T; onChange: (value: T) => void };

/** One of a few, where the mark slides to the one that's on. */
export function Segmented<T extends string>({ label, options, value, onChange }: SegmentedProps<T>) {
  const id = useId();
  return (
    <div className={styles.segmented} role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} aria-pressed={o.value === value} onClick={() => onChange(o.value)}>
          {o.value === value && <motion.span layoutId={id} className={styles.thumb} transition={SNAP} />}
          <span>{o.label}</span>
        </button>
      ))}
    </div>
  );
}

/** Something to know about, with what can be done about it. */
export const Message = ({ children, actions, role }: { children: ReactNode; actions?: ReactNode; role?: "status" | "alert" }) => (
  <div className={styles.message} data-ground="surface" role={role}>
    {children}
    {actions && <div className="actions">{actions}</div>}
  </div>
);

/** Long enough to read a letter, in ms, also for someone who reads slowly. */
const READING = 100;

/** A short message at the top that never gets in the way of what's under it. */
export function Toast({ text, onClose, close }: { text: string; onClose: () => void; close: ReactNode }) {
  /** Someone is on it, so it waits for them. */
  const [held, setHeld] = useState(false);
  const leave = useEffectEvent(onClose);
  useEffect(() => {
    if (!text || held) return;
    const timer = setTimeout(leave, Math.max(8000, text.length * READING));
    return () => clearTimeout(timer);
  }, [text, held]);
  return (
    <div className={styles.toast} role="alert" onPointerEnter={() => setHeld(true)} onPointerLeave={() => setHeld(false)} onFocus={() => setHeld(true)} onBlur={() => setHeld(false)}>
      <AnimatePresence>
        {text && (
          <motion.p key={text} initial={{ opacity: 0, y: -16 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, transition: { duration: 0.12 } }} transition={SNAP}>
            <span>{text}</span>
            <IconButton
              onClick={() => {
                setHeld(false);
                onClose();
              }}
              aria-label="Close message"
            >
              {close}
            </IconButton>
          </motion.p>
        )}
      </AnimatePresence>
    </div>
  );
}

/** Pulled down this far, or this fast, a sheet on a phone closes. */
const PULL = { far: 90, fast: 500 };

/**
 * Sits beside the photos, or below them on a phone, so the effect of each change shows at once.
 * It takes the focus when it opens and gives it back as soon as it starts to close.
 */
export function Sheet({ title, close, onClose, onKeyDown, children }: { title: string; close: ReactNode; onClose: () => void; onKeyDown?: (e: KeyboardEvent) => void; children: ReactNode }) {
  const ref = useRef<HTMLElement>(null);
  const drag = useDragControls();
  const [below] = useState(() => window.matchMedia("(max-width: 760px) and (orientation: portrait)").matches);
  const present = useIsPresent();
  useLayoutEffect(() => {
    if (!present) return;
    const sheet = ref.current;
    const opener = document.activeElement as HTMLElement | null;
    sheet?.focus({ preventScroll: true });
    return () => {
      if (opener?.isConnected && opener !== document.body) opener.focus({ preventScroll: true });
    };
  }, [present]);
  const away = below ? { y: "100%" } : { x: "100%" };
  return (
    <motion.section
      ref={ref}
      className={styles.sheet}
      data-ground="surface"
      aria-label={title}
      tabIndex={-1}
      onKeyDown={onKeyDown}
      initial={away}
      animate={{ x: 0, y: 0 }}
      exit={{ ...away, pointerEvents: "none", transition: { duration: 0.16 } }}
      transition={GLIDE}
      drag={below ? "y" : false}
      dragListener={false}
      dragControls={drag}
      dragConstraints={{ top: 0, bottom: 0 }}
      dragElastic={{ top: 0, bottom: 1 }}
      onDragEnd={(_, { offset, velocity }) => (offset.y > PULL.far || velocity.y > PULL.fast) && onClose()}
    >
      <header className={styles.sheetTop} onPointerDown={(e) => below && !(e.target as Element).closest("button") && drag.start(e)}>
        <h2>{title}</h2>
        <IconButton onClick={onClose} aria-label={`Close ${title.toLowerCase()}`}>
          {close}
        </IconButton>
      </header>
      {children}
    </motion.section>
  );
}
