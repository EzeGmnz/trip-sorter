import { useState, useSyncExternalStore } from "react";
import { isZoomed, WHOLE, type View } from "./zoom";

/**
 * How closely photos are shown. It changes with every move of a finger, so it lives outside the page:
 * only the photos that show it draw again.
 */
export class LiveView {
  private now = WHOLE;
  private listeners = new Set<() => void>();

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  };

  get = () => this.now;

  set = (view: View) => {
    if (view === this.now) return;
    this.now = view;
    this.listeners.forEach((listener) => listener());
  };
}

export const useLiveView = () => useState(() => new LiveView())[0];
export const useView = (view: LiveView) => useSyncExternalStore(view.subscribe, view.get, () => WHOLE);
export const useZoomed = (view: LiveView) =>
  useSyncExternalStore(
    view.subscribe,
    () => isZoomed(view.get()),
    () => false,
  );
