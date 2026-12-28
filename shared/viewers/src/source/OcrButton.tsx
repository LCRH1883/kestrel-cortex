import { ScanOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Popconfirm, Tooltip } from "antd";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { api, type RunSummary } from "@caseorg/api-client/api";
import { useReadOnly } from "./readOnly";

interface Props {
  code: string;
  label: string;
  version: number;
  /** Newest processing run for the version (from the reader model). */
  run: RunSummary | null | undefined;
}

const CONFIRM =
  "Every page is read again with OCR, and that text is used for search, selection and citing. The original file " +
  "is kept unchanged. This can take a few minutes.";

/** Starts OCR on one version as a new processing generation. */
function useOcr({ code, label, version }: Props) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  return useMutation({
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
}

/**
 * Runs OCR on a PDF or image as a new processing generation. For a PDF every page is OCR'd,
 * replacing the text used for search and selection; the stored original is never changed.
 */
export function OcrButton(props: Props) {
  const { run } = props;
  const readOnly = useReadOnly();
  const ocr = useOcr(props);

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
        <div style={{ maxWidth: 280 }}>{CONFIRM}</div>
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

/**
 * The reader toolbar's ⋯ menu: Run OCR is an occasional action, so it sits there instead of on the toolbar.
 * While a run is going the entry is disabled and says so; the reader shows processing progress itself.
 */
export function OcrMenu(props: Props) {
  const { run } = props;
  const readOnly = useReadOnly();
  const ocr = useOcr(props);
  const { modal } = AntApp.useApp();
  if (readOnly) return null;
  const busy = run?.status === "pending" || run?.status === "running" || ocr.isPending;
  const done = run?.forced_ocr && run.status === "ready";
  return (
    <MoreMenu
      label="More reader actions"
      items={[
        {
          key: "ocr",
          label: busy ? (run?.forced_ocr ? "OCR running…" : "Processing…") : done ? "OCR again…" : "Run OCR…",
          icon: <ScanOutlined />,
          disabled: busy,
          reason: "Wait for the current run to finish",
          onSelect: () =>
            modal.confirm({ title: "Run OCR on this file?", content: CONFIRM, okText: "Run OCR", onOk: () => ocr.mutate() }),
        },
      ]}
    />
  );
}
