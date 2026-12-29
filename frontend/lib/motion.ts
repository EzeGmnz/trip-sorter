import type { Transition } from "motion/react";

/** For controls: over before anyone could wait for it. */
export const SNAP: Transition = { type: "spring", stiffness: 700, damping: 45, mass: 0.7 };
/** For photos and panels. */
export const GLIDE: Transition = { type: "spring", stiffness: 420, damping: 41 };

/** Animations started from code don't go through MotionConfig, so they ask here. */
export const reducedMotion = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
