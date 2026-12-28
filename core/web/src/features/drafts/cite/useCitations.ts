import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { draftsApi } from "../draftsApi";
import { useOpenTab } from "../panelSlots";
import type { CitationState } from "./citationWords";

/** Ask the Sources panel to show the first citation of a state; `n` tells two equal wishes apart. */
export interface CitationWish { state: CitationState; n: number }

/**
 * The citation check of the draft as last saved. It is asked for again after each save (the revision is in the key),
 * never while typing; until the new answer comes the old numbers stay, marked `stale`.
 */
export function useCitations(code: string, id: number, revision: number, options: {
  enabled?: boolean;
  /** There are edits the check has not seen. */
  unsaved: boolean;
  /** Follow the list too: a save made in Word itself moves the draft on without reloading this editor. */
  followList?: boolean;
}) {
  const openTab = useOpenTab();
  const list = useQuery({ queryKey: ["drafts", code], queryFn: () => draftsApi.list(code), enabled: !!options.followList });
  const listed = options.followList ? list.data?.find((d) => d.id === id)?.head_revision ?? 0 : 0;
  const head = Math.max(revision, listed);
  const query = useQuery({
    queryKey: ["draft-citations", code, id, head],
    queryFn: () => draftsApi.citations(code, id),
    enabled: options.enabled !== false,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });
  const [wish, setWish] = useState<CitationWish | null>(null);
  const show = useCallback((state: CitationState) => {
    openTab("sources");
    setWish((w) => ({ state, n: (w?.n ?? 0) + 1 }));
  }, [openTab]);
  return {
    check: query.data,
    loading: query.isPending && query.isFetching,
    stale: options.unsaved || query.isPlaceholderData,
    failed: query.isError,
    retry: () => void query.refetch(),
    wish,
    show,
  };
}

export type Citations = ReturnType<typeof useCitations>;
