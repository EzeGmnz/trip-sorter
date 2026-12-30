"use client";

import { motion } from "motion/react";
import { useId, useLayoutEffect, useRef, type ReactNode } from "react";
import { toneStyle, type Color } from "@/lib/color";
import "@/lib/focus";
import { GLIDE } from "@/lib/motion";
import { opened } from "@/lib/say";
import { Button } from "./ui";

type Props = { title: string; onClose: () => void; children: ReactNode; full?: boolean; /** Near the top of the screen, so a phone's keyboard leaves room for what's in it. The title is only read out. */ top?: boolean; /** Of the photo it shows. */ color?: Color | null };

/** The browser's own modal: it keeps focus inside and gives it back when it closes. */
export function Dialog({ title, onClose, children, full, top, color }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useLayoutEffect(() => {
    const dialog = ref.current;
    const opener = document.activeElement as HTMLElement | null;
    dialog?.showModal();
    dialog?.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    const closed = dialog && opened(dialog);
    return () => {
      closed?.();
      dialog?.close();
      // Safari doesn't focus buttons on click, so there may be nothing to go back to.
      if (opener?.isConnected && opener !== document.body) opener.focus({ preventScroll: true });
    };
  }, []);
  return (
    <motion.dialog
      ref={ref}
      initial={full ? { opacity: 0 } : { opacity: 0, y: top ? -24 : 24 }}
      animate={full ? { opacity: 1 } : { opacity: 1, y: 0 }}
      transition={full ? { duration: 0.12 } : GLIDE}
      className={full ? "full" : top ? "top" : undefined}
      data-tone={color ? "" : undefined}
      style={toneStyle(color)}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="dialog-body">
        <h2 id={titleId} className={full || top ? "visually-hidden" : undefined}>
          {title}
        </h2>
        {children}
      </div>
    </motion.dialog>
  );
}

type ConfirmProps = { title: string; children?: ReactNode; confirm: string; busy?: boolean; disabled?: boolean; danger?: boolean; onConfirm: () => void; onClose: () => void };

export function Confirm({ title, children, confirm, busy, disabled, danger, onConfirm, onClose }: ConfirmProps) {
  return (
    <Dialog title={title} onClose={onClose}>
      {children}
      <div className="dialog-actions">
        <Button onClick={onClose} data-autofocus>
          Cancel
        </Button>
        <Button kind={danger ? "danger" : "primary"} onClick={onConfirm} disabled={busy || disabled}>
          {confirm}
        </Button>
      </div>
    </Dialog>
  );
}
