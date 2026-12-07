/**
 * "What did I last open here?" kept per browser, so a screen can reopen it instead of starting empty.
 * Storage may be blocked or full; every access is guarded and a miss just means "nothing remembered".
 */
const PREFIX = "caseorg:last:";

export function readLast(key: string): string | undefined {
  try {
    return localStorage.getItem(PREFIX + key) ?? undefined;
  } catch {
    return undefined;
  }
}

export function writeLast(key: string, value: string | undefined) {
  try {
    if (value) localStorage.setItem(PREFIX + key, value);
    else localStorage.removeItem(PREFIX + key);
  } catch {
    /* storage unavailable */
  }
}

/** Keys used by more than one screen. */
export const lastKeys = {
  /** The allegation last opened in the claims workbench, per case. */
  claim: (code: string) => `claim:${code}`,
  /** The Act or regulation last opened in Legislation, per jurisdiction. */
  legislation: (jur: string) => `legislation:${jur}`,
};
