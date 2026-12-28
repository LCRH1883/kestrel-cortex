import { CopyOutlined, ExportOutlined, EyeOutlined, FileSearchOutlined, LinkOutlined, ReloadOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp } from "antd";
import { api, type CoverageSource } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { OPEN_NEW } from "../settings/newWindow";

/** Queue an incomplete source's processing again (the details panel's Retry). */
export function useRetrySource(code: string) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  return useMutation({
    mutationFn: (r: CoverageSource) =>
      api(`proceedings/${code}/evidence/${r.label}/versions/${r.version}/retry`, { method: "POST" }),
    onSuccess: (_, r) => {
      message.success(`${r.label}: processing queued again`);
      qc.invalidateQueries({ queryKey: ["evidence", code] });
      qc.invalidateQueries({ queryKey: ["health"] });
    },
    onError: (e: Error) => message.error(e.message),
  });
}

/** An incomplete source row: show its details, open it in Evidence, retry it, copy its label. */
export function sourceMenuItems(
  code: string,
  r: CoverageSource,
  a: { select: () => void; go: (url: string) => void; retry: () => void; busy: boolean; copy: (text: string, what: string) => void },
): ContextMenuItem[] {
  const url = evidenceUrl(code, r.label);
  const canRetry = !!r.extraction?.can_retry;
  return [
    { key: "details", label: "Show details", icon: <EyeOutlined />, onSelect: a.select },
    { key: "open", label: "Open in Evidence", icon: <FileSearchOutlined />, onSelect: () => a.go(url) },
    { key: "tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => window.open(url, "_blank", "noopener") },
    { type: "divider" },
    {
      key: "retry",
      label: "Retry",
      icon: <ReloadOutlined />,
      disabled: !canRetry || a.busy,
      reason: !canRetry ? "This source cannot be retried" : "Already queued",
      onSelect: a.retry,
    },
    { type: "divider" },
    { key: "copy-label", label: "Copy label", icon: <CopyOutlined />, onSelect: () => a.copy(r.label, "Label") },
    { key: "copy-link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => a.copy(window.location.origin + url, "Link") },
  ];
}
