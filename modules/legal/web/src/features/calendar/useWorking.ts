import { useState } from "react";

/** One job at a time in the calendar window: which one runs (its button spins) and what went wrong. */
export function useWorking() {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function run(key: string, job: () => Promise<void>) {
    setBusy(key);
    setError(null);
    try {
      await job();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }
  return { busy, error, clearError: () => setError(null), run };
}

export type Working = ReturnType<typeof useWorking>;
