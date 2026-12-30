/** What the keyboard was on last. A press with a mouse or finger starts over, because then nothing is waiting for a key. */
let last: Element | undefined;
/** The part of the page that was in, also once it's gone from it. */
let place: Element | null = null;

if (typeof document !== "undefined") {
  document.addEventListener("focusin", ({ target }) => {
    if (!(target instanceof Element) || !target.matches(":focus-visible")) return;
    last = target;
    place = target.closest("section");
  });
  // Safari doesn't focus what's pressed, so anything that gets the focus next counts as `:focus-visible` there. The style sheet hides that ring until a key is used.
  const { dataset } = document.documentElement;
  document.addEventListener("keydown", () => delete dataset.pressed, true);
  document.addEventListener(
    "pointerdown",
    () => {
      last = undefined;
      dataset.pressed = "";
    },
    true,
  );
}

/** Whether the keyboard was in this section last. */
export const was = (section: Element | null) => !!section && place === section;

/**
 * Goes on from here if the keyboard is nowhere, because what it was on went away or can't be pressed anymore. Tab and a screen reader would start at the top again.
 * On its own, from the button next to it.
 */
export function land(on: HTMLElement | null | undefined = last?.parentElement?.querySelector<HTMLElement>("button:enabled")) {
  const now = document.activeElement;
  if (!on || !last || (now && now !== document.body && now !== last)) return;
  if (last.isConnected && last.checkVisibility() && !last.matches(":disabled")) {
    // It was only disabled for a moment, but Safari let go of it.
    if (now !== last) (last as HTMLElement).focus({ preventScroll: true });
    return;
  }
  // Not a control, so it's only a place to go on from.
  if (on.tabIndex < 0) on.tabIndex = -1;
  on.focus({ preventScroll: true });
}

/** Longer than anything takes to leave the page, or a short request to be answered, in ms. */
const GONE = 400;

/** For an effect. It lands a moment later, because what's leaving has the keyboard until it's gone. */
export function landSoon(find: () => HTMLElement | null | undefined) {
  const timer = setTimeout(() => land(find() ?? null), GONE);
  return () => clearTimeout(timer);
}

/** Remembers a button that can't be pressed while it's busy, which lets go of the keyboard. The answer gives it back, if nothing else took it. */
export function hold() {
  const from = last === document.activeElement ? (last as HTMLElement | undefined) : undefined;
  return () =>
    requestAnimationFrame(() => {
      if (from?.isConnected && document.activeElement === document.body) from.focus({ preventScroll: true });
    });
}
