import { CheckOutlined, FileSearchOutlined, FileTextOutlined, UndoOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp } from "antd";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { copyItem, copyLinkItem, newTabItem, tidy, useMenuKit } from "../../claims/menuKit";
import { errorText, sgApi, sgKeys } from "./api";
import type { ReviewAction, SuggestionSummary } from "./types";

/**
 * The menu of a suggestion row: review it, the one-step decisions the review pane offers (accept when its
 * citations check out, reopen a rejected one), then open/copy. Reject and set-aside take a note, so they open
 * the review pane.
 */
export function useSuggestionMenu(
  code: string,
  onSelect: (r: SuggestionSummary) => void,
  hrefOf: (localId: string) => string,
) {
  const kit = useMenuKit();
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  const review = useMutation({
    mutationFn: ({ r, action }: { r: SuggestionSummary; action: ReviewAction }) =>
      sgApi.review(code, r.local_id, { revision: r.revision, action }),
    onSuccess: (_next, { r, action }) => {
      qc.invalidateQueries({ queryKey: sgKeys.all(code) });
      if (action === "accept") qc.invalidateQueries({ queryKey: ["graph", code] });
      message.success(
        action === "accept"
          ? `Accepted ${r.local_id}: added to the working analysis.`
          : `${r.local_id} is proposed again, waiting for review.`,
      );
    },
    onError: (e) => message.error(errorText(e, "suggestion")),
  });
  return (r: SuggestionSummary): ContextMenuItem[] => {
    const path = hrefOf(r.local_id);
    const canAccept = r.status === "proposed" && r.citations_ok && r.problem_count === 0;
    return tidy([
      { key: "review", label: "Review", icon: <FileSearchOutlined />, onSelect: () => onSelect(r) },
      canAccept && {
        key: "accept",
        label: "Accept",
        icon: <CheckOutlined />,
        onSelect: () => review.mutate({ r, action: "accept" }),
      },
      r.status !== "accepted" &&
        r.status !== "rejected" && {
          key: "decide",
          label: "Reject or set aside…",
          icon: <FileTextOutlined />,
          onSelect: () => onSelect(r),
        },
      r.status === "rejected" && {
        key: "reopen",
        label: "Reopen",
        icon: <UndoOutlined />,
        onSelect: () => review.mutate({ r, action: "reopen" }),
      },
      { type: "divider" },
      newTabItem(kit, path),
      copyLinkItem(kit, path),
      copyItem(kit, "copy-id", `Copy ${r.local_id}`, r.local_id),
      copyItem(kit, "copy-text", "Copy what it would add", `${r.kind_label}: ${r.title}`),
    ]);
  };
}
