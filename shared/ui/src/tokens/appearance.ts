import { useSyncExternalStore } from "react";
import type { Mode } from "./palette";

/**
 * How the app looks on this computer: theme, row height and motion. Kept in the browser's storage, never sent anywhere.
 * `applyAppearance` puts the choice on the root element, where tokens.css reads it.
 */
export interface Appearance {
  theme: "light" | "dark" | "system";
  rows: "comfortable" | "compact";
  /** "system" follows the computer's own reduced-motion setting. */
  motion: "system" | "reduce";
}

const KEY = "caseorg:appearance";
const DEFAULTS: Appearance = { theme: "light", rows: "comfortable", motion: "system" };
const listeners = new Set<() => void>();

function read(): Appearance {
  try {
    return { ...DEFAULTS, ...(JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Appearance>) };
  } catch {
    return DEFAULTS; // storage unavailable or unreadable
  }
}

let current = read();
const asks = (query: string) => typeof window !== "undefined" && !!window.matchMedia?.(query).matches;

export function themeMode(a: Appearance): Mode {
  if (a.theme === "system") return asks("(prefers-color-scheme: dark)") ? "dark" : "light";
  return a.theme;
}

export const motionReduced = (a: Appearance) => a.motion === "reduce" || asks("(prefers-reduced-motion: reduce)");

export function applyAppearance(a: Appearance = current) {
  const root = document.documentElement;
  root.dataset.theme = themeMode(a);
  root.dataset.rows = a.rows;
  root.dataset.motion = a.motion;
}

export function setAppearance(next: Partial<Appearance>) {
  current = { ...current, ...next };
  try {
    localStorage.setItem(KEY, JSON.stringify(current));
  } catch {
    /* not remembered; still applies now */
  }
  changed();
}

function changed() {
  applyAppearance();
  listeners.forEach((l) => l());
}

let watching = false;
function subscribe(listener: () => void) {
  if (!watching) {
    watching = true;
    // Another window of the app changed it, or the computer switched to its night colours.
    window.addEventListener("storage", (e) => {
      if (e.key !== KEY) return;
      current = read();
      changed();
    });
    for (const q of ["(prefers-color-scheme: dark)", "(prefers-reduced-motion: reduce)"])
      window.matchMedia?.(q).addEventListener("change", () => {
        current = { ...current };
        changed();
      });
  }
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

export const useAppearance = (): Appearance => useSyncExternalStore(subscribe, () => current);
