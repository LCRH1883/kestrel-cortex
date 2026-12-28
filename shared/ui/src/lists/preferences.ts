type Changes = Record<string, string | null>;

/** Keep updates in order and coalesce edits made while a save is in flight. */
export function preferenceStore(initial: Record<string, string>, save: (changes: Changes) => Promise<void>, failed: () => void) {
  const values = new Map(Object.entries(initial));
  const listeners = new Set<() => void>();
  let pending: Changes = {};
  let saving = false;
  async function flush() {
    if (saving || !Object.keys(pending).length) return;
    saving = true;
    const batch = pending;
    pending = {};
    try {
      await save(batch);
    } catch {
      pending = { ...batch, ...pending };
      failed();
      saving = false;
      return;
    }
    saving = false;
    await flush();
  }
  return {
    subscribe(notify: () => void) {
      listeners.add(notify);
      return () => { listeners.delete(notify); };
    },
    get: (key: string) => values.get(key),
    set(key: string, value: string | null) {
      if ((values.get(key) ?? null) === value) return;
      if (value === null) values.delete(key);
      else values.set(key, value);
      pending[key] = value;
      for (const notify of listeners) notify();
      void flush();
    },
    flush,
  };
}

export function readSetting<T>(raw: string | undefined, fallback: T): T {
  if (!raw) return fallback;
  try {
    const value = JSON.parse(raw);
    if (fallback === null) return typeof value === "number" || typeof value === "string" ? value as T : fallback;
    if (Array.isArray(fallback)) return Array.isArray(value) ? value as T : fallback;
    if (typeof value !== typeof fallback || value === null || Array.isArray(value)) return fallback;
    if (typeof fallback === "object") {
      for (const [key, item] of Object.entries(fallback as object)) {
        if (value[key] == null || typeof item !== typeof value[key] || Array.isArray(item) !== Array.isArray(value[key])) return fallback;
      }
    }
    return value;
  } catch {
    return fallback;
  }
}
