import type { Anchor } from "@caseorg/viewers/pdf/types";

type ChatAnchorLocation = Pick<Anchor, "id" | "label" | "version" | "run">;

export function readerAnchorId(value: string | null): number | undefined {
  if (!value || !/^\d+$/.test(value)) return undefined;
  const id = Number(value);
  return Number.isSafeInteger(id) && id > 0 ? id : undefined;
}

export function chatReaderTarget(
  label: string,
  version: number,
  requested: string | null,
  focus: { pending: boolean; anchor?: ChatAnchorLocation },
) {
  if (requested === null) return { state: "ready", at: { v: version } } as const;
  const id = readerAnchorId(requested);
  if (id && focus.pending) return { state: "pending" } as const;
  const anchor = focus.anchor;
  if (!id || !anchor || anchor.id !== id || anchor.label !== label || anchor.version !== version) {
    return { state: "unavailable" } as const;
  }
  return { state: "ready", at: { v: version, anchor: id, gen: anchor.run?.generation } } as const;
}
