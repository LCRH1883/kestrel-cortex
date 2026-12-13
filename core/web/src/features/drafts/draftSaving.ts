import type { ConflictBody, DraftDetail, SaveOutcome } from "./draftsApi";

export type SaveState =
  | { kind: "clean" | "saved"; rev: number; at: string }
  | { kind: "dirty" | "saving" }
  | { kind: "failed"; message: string }
  | { kind: "conflict"; conflict: ConflictBody };

// Markdown is compared as text. SuperDoc supplies an edit sequence until we export its bytes.
type Edit = { value: string | number; title: string };
type Snapshot<Body> = { edit: Edit; key: string; body: Promise<Body> };

export interface DraftSavingOptions<Body> {
  initial: Pick<DraftDetail, "revision">;
  current: () => Edit;
  capture: (edit: Edit, base: number) => Promise<Body>;
  submit: (body: Body, title: string, base: number, key: string) => Promise<SaveOutcome>;
  clear: () => void | Promise<void>;
  onState: (state: SaveState) => void;
  onSaved: (draft: DraftDetail) => void;
  newKey: () => string;
  retryable: (error: unknown) => boolean;
  delay: number;
  retryDelay: number;
}

function same(a: Edit, b: Edit) {
  return a.value === b.value && a.title === b.title;
}

/** One queue per mounted draft. An export can outlive its editor and a request can outlive its export. */
export function createDraftSaving<Body>(options: DraftSavingOptions<Body>) {
  let base = options.initial.revision.number;
  let at = options.initial.revision.created_at;
  let acknowledged = options.current();
  let conflict: { edit: Edit; revision: number } | undefined;
  let pending: Snapshot<Body> | undefined;
  let captured = Promise.resolve();
  let detached = false;
  let sending = false;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const dirty = () => !same(options.current(), acknowledged);
  const busy = () => sending || !!conflict || dirty();
  function notify(state: SaveState) {
    if (!detached) options.onState(state);
  }

  // Never run two SuperDoc exports at once. Retrying an upload reuses the exact bytes and key.
  function snapshot() {
    const edit = options.current();
    if (pending && same(edit, pending.edit)) return pending;
    const body = captured.then(() => options.capture(edit, base));
    const job = { edit, key: options.newKey(), body };
    pending = job;
    captured = body.then(
      () => {},
      () => {
        if (pending === job) pending = undefined; // failed export, no bytes to retry
      },
    );
    return job;
  }

  function schedule(delay: number) {
    clearTimeout(timer);
    if (!detached) timer = setTimeout(save, delay);
  }

  async function save() {
    clearTimeout(timer);
    if (sending || conflict || !dirty()) return;
    sending = true;
    notify({ kind: "saving" });
    const job = snapshot();
    try {
      const outcome = await options.submit(await job.body, job.edit.title, base, job.key);
      if (pending === job) pending = undefined;
      if (outcome.kind === "conflict") {
        conflict = { edit: job.edit, revision: outcome.conflict.saved_revision };
        notify({ kind: "conflict", conflict: outcome.conflict });
        return;
      }
      const saved = outcome.draft;
      base = saved.revision.number;
      at = saved.revision.created_at;
      acknowledged = job.edit;
      options.onSaved(saved);
      if (dirty()) {
        notify({ kind: "dirty" });
        schedule(options.delay);
      } else {
        notify({ kind: "saved", rev: base, at });
        void options.clear();
      }
    } catch (error) {
      notify({ kind: "failed", message: error instanceof Error ? error.message : String(error) });
      if (options.retryable(error)) schedule(options.retryDelay);
    } finally {
      sending = false;
      // On navigation the newest edit is already exported. Use the acknowledged parent if available.
      if (detached && pending && pending !== job && !conflict) void save();
    }
  }

  function changed() {
    clearTimeout(timer);
    if (detached || conflict || sending) return;
    if (!dirty()) {
      pending = undefined;
      void options.clear();
      notify({ kind: "clean", rev: base, at });
      return;
    }
    notify({ kind: "dirty" });
    schedule(options.delay);
  }

  function close() {
    clearTimeout(timer);
    detached = true;
    // Capture now, even when an older upload is stalled. Hold the editor only until export completes.
    if (sending || dirty()) {
      snapshot();
      void save();
    }
    return captured;
  }

  function reset(revision: DraftDetail["revision"]) {
    clearTimeout(timer);
    base = revision.number;
    at = revision.created_at;
    acknowledged = options.current();
    conflict = pending = undefined;
    void options.clear();
    notify({ kind: "clean", rev: base, at });
  }

  // A history copy never acknowledges the editor. Even a conflict copy only covers its own snapshot.
  function canLeaveAfterCopy(conflictRevision?: number) {
    if (detached) return false;
    if (conflictRevision === undefined) return !busy();
    if (!conflict || conflict.revision !== conflictRevision || !same(conflict.edit, options.current())) return false;
    acknowledged = conflict.edit;
    conflict = undefined;
    void options.clear();
    return true;
  }

  return {
    get base() { return base; },
    get active() { return !detached; },
    start() { detached = false; },
    setBase(revision: number) {
      base = revision;
      conflict = pending = undefined;
    },
    unchangedConflict: () => !!conflict && same(conflict.edit, options.current()),
    busy, save, changed, close, reset, canLeaveAfterCopy,
  };
}
