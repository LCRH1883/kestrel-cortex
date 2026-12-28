import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, Button, Tooltip } from "antd";
import { api, type RunSummary } from "@caseorg/api-client/api";
import { StatusDot, type Tone } from "./StatusDot";

export const RUN_TONE: Record<string, Tone> = {
  pending: "pending",
  running: "running",
  ready: "ok",
  needs_review: "warn",
  failed: "err",
  unsupported: "neutral",
};

/** Processing state as a shaped mark and text, with its reason and a specific Retry action. */
export function ProcessingStatus({
  run,
  code,
  label,
  version,
  compact = false,
  readOnly = false,
}: {
  run: RunSummary | null;
  code: string;
  label: string;
  version: number;
  compact?: boolean;
  readOnly?: boolean;
}) {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const retry = useMutation({
    mutationFn: () => api(`proceedings/${code}/evidence/${label}/versions/${version}/retry`, { method: "POST" }),
    onSuccess: () => {
      message.success(`${label}: processing queued again`);
      queryClient.invalidateQueries({ queryKey: ["evidence", code] });
      queryClient.invalidateQueries({ queryKey: ["health"] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  if (!run) return <StatusDot tone="neutral">No processing</StatusDot>;

  const detail =
    run.status === "ready"
      ? [
          run.page_count ? `${run.page_count} ${run.page_count === 1 ? "page" : "pages"}` : "",
          run.ocr_pages.length ? `OCR on page ${run.ocr_pages.join(", ")}` : "",
        ].filter(Boolean).join(", ")
      : run.error;

  const retryButton = !readOnly && run.can_retry && (
    <Button
      type="link"
      size="small"
      style={{ padding: 0, height: 20 }}
      loading={retry.isPending}
      aria-label={`Retry processing ${label}`}
      onClick={(e) => {
        e.stopPropagation();
        retry.mutate();
      }}
    >
      Retry
    </Button>
  );

  if (compact) {
    return (
      <span style={{ display: "inline-flex", alignItems: "center", gap: 8, minWidth: 0 }}>
        <Tooltip title={detail || undefined}>
          <StatusDot tone={RUN_TONE[run.status] ?? "neutral"}>{run.status_label}</StatusDot>
        </Tooltip>
        {retryButton}
      </span>
    );
  }

  return (
    <span style={{ display: "inline-flex", flexWrap: "wrap", alignItems: "baseline", columnGap: 8 }}>
      <StatusDot tone={RUN_TONE[run.status] ?? "neutral"}>{run.status_label}</StatusDot>
      {detail && (
        <span style={{ fontSize: 12, color: run.status === "ready" ? "var(--c-text-3)" : "var(--c-warn)" }}>
          {run.failed_step && run.status !== "ready" ? `${run.failed_step}: ` : ""}
          {detail}
        </span>
      )}
      {retryButton}
    </span>
  );
}
