import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, type RefObject } from "react";
import type { PopChannel } from "./popChannel";

/**
 * A change saved in one window shows in the others: tells them after each save, and returns what to do when told.
 * Only the fact that something changed is sent; each window reads its own data again.
 */
export function useSharedChanges(channel: RefObject<PopChannel | null>): () => void {
  const client = useQueryClient();
  useEffect(() => {
    let wait = 0;
    const stop = client.getMutationCache().subscribe((event) => {
      if (event.type !== "updated" || event.action.type !== "success") return;
      window.clearTimeout(wait);
      wait = window.setTimeout(() => channel.current?.send({ type: "changed" }), 300);
    });
    return () => { stop(); window.clearTimeout(wait); };
  }, [client, channel]);
  return useCallback(() => void client.invalidateQueries(), [client]);
}
