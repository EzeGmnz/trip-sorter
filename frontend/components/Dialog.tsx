"use client";

import { useId, useLayoutEffect, useRef, type ReactNode } from "react";

type Props = { title: string; onClose: () => void; children: ReactNode; full?: boolean };

/** The browser's own modal: it keeps focus inside and gives it back when it closes. */
export function Dialog({ title, onClose, children, full }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useLayoutEffect(() => {
    const dialog = ref.current;
    const opener = document.activeElement as HTMLElement | null;
    dialog?.showModal();
    dialog?.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    return () => {
      dialog?.close();
      // Safari doesn't focus buttons on click, so there may be nothing to go back to.
      if (opener?.isConnected && opener !== document.body) opener.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={ref}
      className={full ? "full" : undefined}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="dialog-body">
        <h2 id={titleId} className={full ? "visually-hidden" : undefined}>
          {title}
        </h2>
        {children}
      </div>
    </dialog>
  );
}

type ConfirmProps = { title: string; children?: ReactNode; confirm: string; busy?: boolean; disabled?: boolean; danger?: boolean; onConfirm: () => void; onClose: () => void };

export function Confirm({ title, children, confirm, busy, disabled, danger, onConfirm, onClose }: ConfirmProps) {
  return (
    <Dialog title={title} onClose={onClose}>
      {children}
      <div className="dialog-actions">
        <button className="button" onClick={onClose} data-autofocus>
          Cancel
        </button>
        <button className={danger ? "button danger" : "button primary"} onClick={onConfirm} disabled={busy || disabled}>
          {confirm}
        </button>
      </div>
    </Dialog>
  );
}
