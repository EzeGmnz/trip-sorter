import { useSyncExternalStore } from "react";

/** Quick presses in a row are told as one: only the last says where someone is now. */
const PAUSE = 120;

const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};
const changed = () => listeners.forEach((listener) => listener());

const dialogs: HTMLDialogElement[] = [];
/** Nothing after a dialog opens or closes, or its old words would be read again in the new place. */
let said: string | undefined;
let timer: ReturnType<typeof setTimeout>;

const top = () => dialogs.at(-1) ?? document.body;

/** A dialog covers the page and takes it away from screen readers, so messages go in the last one that opened. */
export function opened(dialog: HTMLDialogElement) {
  dialogs.push(dialog);
  said = undefined;
  changed();
  return () => {
    dialogs.splice(dialogs.indexOf(dialog), 1);
    said = undefined;
    changed();
  };
}

/** Where messages belong now. */
export const useTop = () => useSyncExternalStore(subscribe, top);

/** Tells a screen reader what others see happen, like which photo comes next. Nothing shows. */
export function say(text: string) {
  clearTimeout(timer);
  timer = setTimeout(() => {
    // The same words twice would be no news, so one of them ends in a space that isn't read.
    said = said === text ? `${text}\u00a0` : text;
    changed();
  }, PAUSE);
}

const latest = () => said;
/** What was said last. */
export const useSaid = () => useSyncExternalStore(subscribe, latest);
