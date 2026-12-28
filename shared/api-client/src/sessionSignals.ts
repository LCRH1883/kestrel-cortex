/** What the automatic sign-out (shared/ui/src/session) needs to hear from `api()`, without either knowing the other. */

const listeners = new Set<() => void>();
let writes = 0;

/** The server refused a request as not signed in, or not allowed (401 or 403). */
export function reportRefused(): void {
  listeners.forEach((l) => l());
}

export function onRefused(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Count a request that changes something until it is answered: nobody is signed out in the middle of an upload. */
export function writeStarted(): () => void {
  writes += 1;
  let done = false;
  return () => {
    if (!done) writes -= 1;
    done = true;
  };
}

export const writing = (): boolean => writes > 0;
