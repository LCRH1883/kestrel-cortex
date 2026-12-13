import { ApiError } from "@caseorg/api-client/api";

export interface EditedFileCheck {
  changed: boolean;
  mtime_ms: number;
  content_base64?: string | null;
}

type WatchOptions = {
  initial: { mtime: number; bytes: string };
  read: (since: number) => Promise<EditedFileCheck>;
  save: (bytes: string, key: string) => Promise<void>;
  saved: () => void;
  failed: (message: string, stopped: boolean) => void;
};

/** Retry the same bytes and key before reading a newer edit. A lost response may mean
 * the server already saved that revision, so replacing the pending edit is unsafe. */
export function editPoller({ initial, read, save, saved, failed }: WatchOptions) {
  let acknowledged = initial;
  let pending: { mtime: number; bytes: string; key: string } | undefined;
  let busy = false;
  let stopped = false;
  let retryAt = 0;
  let delay = 0;

  return {
    stop() { stopped = true; },
    async poll(now = Date.now()) {
      if (busy || stopped || now < retryAt) return;
      busy = true;
      try {
        if (!pending) {
          const check = await read(acknowledged.mtime);
          if (stopped || !check.changed || !check.content_base64) return;
          if (check.content_base64 === acknowledged.bytes) {
            acknowledged.mtime = check.mtime_ms;
            return;
          }
          pending = { mtime: check.mtime_ms, bytes: check.content_base64, key: crypto.randomUUID() };
        }
        await save(pending.bytes, pending.key);
        acknowledged = pending;
        pending = undefined;
        delay = 0;
        if (!stopped) saved();
      } catch (err) {
        if (stopped) return;
        const message = err instanceof Error ? err.message : String(err);
        const status = err instanceof ApiError ? err.status : 0;
        if (message.includes("no longer accessible") ||
            (status >= 400 && status < 500 && status !== 408 && status !== 429)) {
          stopped = true;
          failed(message, true);
        } else {
          const first = !delay;
          delay = Math.min(delay * 2 || 2000, 60000);
          retryAt = now + delay;
          if (first) failed(message, false);
        }
      } finally {
        busy = false;
      }
    },
  };
}
