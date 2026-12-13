import { ScanOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Popconfirm, Tooltip } from "antd";
import { api, type RunSummary } from "@caseorg/api-client/api";
import { useReadOnly } from "./readOnly";

interface Props {
  code: string;
  label: string;
  version: number;
  /** Newest processing run for the version (from the reader model). */
  run: RunSummary | null | undefined;
}

/**
 * Runs OCR on a PDF or image as a new processing generation. For a PDF every page is OCR'd,
 * replacing the text used for search and selection; the stored original is never changed.
 */
export function OcrButton({ code, label, version, run }: Props) {
  const readOnly = useReadOnly();
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const ocr = useMutation({
    mutationFn: () =>
      api<RunSummary>(`proceedings/${code}/evidence/${encodeURIComponent(label)}/versions/${version}/ocr`, {
        method: "POST",
      }),
    onSuccess: () => {
      message.info("OCR started. The text updates here when it finishes.");
      qc.invalidateQueries({ queryKey: ["reader", code, label, version] });
      qc.invalidateQueries({ queryKey: ["evidence", code, label] });
    },
    onError: (e) => message.error(e instanceof Error ? e.message : "Could not start OCR."),
  });

  const busy = run?.status === "pending" || run?.status === "running";
  if (readOnly) return null;
  if (busy) {
    return (
      <Button size="small" type="text" icon={<ScanOutlined />} loading disabled>
        {run?.forced_ocr ? "OCR running…" : "Processing…"}
      </Button>
    );
  }
  const done = run?.forced_ocr && run.status === "ready";
  return (
    <Popconfirm
      title="Run OCR on this file?"
      description={
        <div style={{ maxWidth: 280 }}>
          Every page is read again with OCR, and that text is used for search, selection and citing. The original file
          is kept unchanged. This can take a few minutes.
        </div>
      }
      okText="Run OCR"
      onConfirm={() => ocr.mutate()}
    >
      <Tooltip
        title={
          done
            ? `OCR text in use${run?.ocr_pages.length ? ` (${run.ocr_pages.length} pages)` : ""}. Run again if it still reads badly.`
            : "Use when text can't be selected, searched or reads garbled"
        }
      >
        <Button size="small" type="text" icon={<ScanOutlined />} loading={ocr.isPending}>
          {done ? "OCR again" : "Run OCR"}
        </Button>
      </Tooltip>
    </Popconfirm>
  );
}
