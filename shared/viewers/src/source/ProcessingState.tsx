import { ReloadOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button } from "antd";
import { api, type RunSummary } from "@caseorg/api-client/api";

interface Props {
  code: string;
  label: string;
  version: number;
  run: RunSummary | null | undefined;
}

const STEP: Record<string, string> = {
  verify: "checking the stored file",
  open: "opening the file",
  render: "rendering the Word file to a fixed PDF",
  sections: "reading the Word structure",
  parse: "reading the file",
  ocr: "running OCR",
  text: "finding text",
  mail: "reading the email",
  mailbox: "splitting the mailbox",
  worker: "processing",
  unexpected: "processing",
};

/** Processing status for the newest generation: waiting, failed (with step and retry), needs review, unsupported. */
export function ProcessingState({ code, label, version, run }: Props) {
  const qc = useQueryClient();
  const retry = useMutation({
    mutationFn: () =>
      api(`proceedings/${code}/evidence/${encodeURIComponent(label)}/versions/${version}/retry`, { method: "POST" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["reader", code, label, version] });
      qc.invalidateQueries({ queryKey: ["pageText", code, label, version] });
      qc.invalidateQueries({ queryKey: ["evidence", code, label] });
    },
  });
  if (!run || run.status === "ready") return null;
  if (run.status === "pending" || run.status === "running") {
    return (
      <div className="src-note" role="status">
        <span>
          <span className="dot" aria-hidden style={{ marginRight: 6 }} />
          {run.status_label}: text for this source is being prepared. Selection is available once it is ready.
        </span>
      </div>
    );
  }
  if (run.status === "unsupported") {
    return <Alert type="warning" showIcon banner title={run.error || "This file type cannot be read in the app yet."} />;
  }
  const step = STEP[run.failed_step] ?? run.failed_step;
  return (
    <Alert
      type={run.status === "failed" ? "error" : "warning"}
      showIcon
      banner
      title={`${run.status_label}${step ? ` while ${step}` : ""}: ${run.error || "no details recorded"}`}
      action={
        run.can_retry ? (
          <Button size="small" icon={<ReloadOutlined />} loading={retry.isPending} onClick={() => retry.mutate()}>
            Retry
          </Button>
        ) : undefined
      }
    />
  );
}
