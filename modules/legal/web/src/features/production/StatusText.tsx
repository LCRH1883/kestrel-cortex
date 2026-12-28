import { StatusChip } from "@caseorg/ui/shell/parts";
import type { EntryState } from "./words";

const TONES: Record<EntryState, "ok" | "warn" | "bad" | "info" | "neutral"> = {
  produced: "ok", ready: "ok", warning: "warn", blocked: "bad", unchecked: "neutral", unavailable: "neutral",
};

/** An entry's state: the words always say it; the chip's mark and colour repeat it. */
export function StatusText({ state, text }: { state: EntryState; text: string }) {
  return <StatusChip tone={TONES[state]}>{text}</StatusChip>;
}
