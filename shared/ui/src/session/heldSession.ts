import { useEffect, useState } from "react";

/**
 * Keeps the last signed-in session while the server says "not signed in", so the screens stay as they are (with any
 * unsaved typing) under the sign-in cover instead of being replaced. Signing out on purpose forgets it.
 */

const listeners = new Set<() => void>();

/** Call when someone signs out on purpose: the next screen is the ordinary sign-in page. */
export function forgetSession(): void {
  listeners.forEach((l) => l());
}

export function useHeldSession<S extends { authenticated: boolean }>(current: S | undefined): S | undefined {
  const [held, setHeld] = useState<{ session: S | null; forgot: S | undefined }>({ session: null, forgot: undefined });
  if (current?.authenticated && current !== held.session && current !== held.forgot) {
    setHeld({ session: current, forgot: undefined });
  }
  useEffect(() => {
    const forget = () => setHeld({ session: null, forgot: current });
    listeners.add(forget);
    return () => void listeners.delete(forget);
  }, [current]);
  if (current?.authenticated) return current;
  return held.session ?? current;
}
