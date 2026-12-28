import { useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import { api } from "@caseorg/api-client/api";
import { formatDateTime } from "@caseorg/ui/time/zoneTime.ts";

/** What saving a tag or restriction did to copies of the item in the case. */
export interface Copies { copies?: string[]; copies_still?: string[] }

/** Which item a review is about. Labels repeat between cases, so every request also says which item is meant: the
 * case's, or (Inbox) the one holding `acquisitionId`. */
export interface ReviewItem { label: string; proceeding?: string; acquisitionId?: number }

/** The requests and messages every part of the private review shares. */
export function useReviewActions({ label, proceeding, acquisitionId }: ReviewItem) {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  return {
    label,
    proceeding,
    queryClient,
    message,
    where: { case: proceeding ?? null, via_acquisition: acquisitionId ?? null },
    post: (path: string, body: unknown) => api<Copies>(path, { method: "POST", body: JSON.stringify(body) }),
    onError: (e: Error) => { message.error(e.message); },
    refresh: () => {
      void queryClient.invalidateQueries({ queryKey: ["item-review", label] });
      void queryClient.invalidateQueries({ queryKey: ["inbox"] });
      void queryClient.invalidateQueries({ queryKey: ["tags"] });
      if (proceeding) void queryClient.invalidateQueries({ queryKey: ["evidence", proceeding] });
    },
    /** Copies in the case take on protection by themselves, and keep it when it is lifted here: say which. */
    said: (what: string, saved: Copies) => {
      if (saved.copies_still?.length) message.warning(`${what} Its copies still have it: ${saved.copies_still.join(", ")}.`, 8);
      else message.success(saved.copies?.length ? `${what} Also added to its copies: ${saved.copies.join(", ")}.` : what);
      void queryClient.invalidateQueries({ queryKey: ["copy-protection"] });
    },
  };
}

export type ReviewActions = ReturnType<typeof useReviewActions>;

export const when = (s: string) => formatDateTime(s);
