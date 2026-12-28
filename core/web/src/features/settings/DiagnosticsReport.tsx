import { CopyOutlined } from "@caseorg/ui/icons";
import { apiUrl } from "@caseorg/api-client/api";
import { useQuery } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Modal, Skeleton } from "antd";
import { useRef, useState } from "react";

async function getReport(): Promise<string> {
  const res = await fetch(apiUrl("settings/diagnostics/report"), { credentials: "same-origin" });
  if (!res.ok) throw new Error("Could not make the report. Try again in a moment.");
  return res.text();
}

/** "Copy report": the exact text first, then Copy. When the browser refuses, the text is selected for ⌘C or Ctrl+C. */
export function DiagnosticsReport() {
  const { message } = AntApp.useApp();
  const [open, setOpen] = useState(false);
  const [blocked, setBlocked] = useState(false);
  const text = useRef<HTMLPreElement>(null);
  const report = useQuery({
    queryKey: ["settings", "diagnostics", "report"],
    queryFn: getReport,
    enabled: open,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });

  async function copy() {
    try {
      await navigator.clipboard.writeText(report.data ?? "");
      message.success("Report copied");
      setOpen(false);
    } catch {
      if (text.current) {
        window.getSelection()?.selectAllChildren(text.current);
        text.current.focus();
      }
      setBlocked(true);
    }
  }

  return (
    <>
      <Button icon={<CopyOutlined />} onClick={() => { setBlocked(false); setOpen(true); }}>Copy report</Button>
      <Modal
        open={open}
        title="Diagnostics report"
        width={760}
        okText="Copy"
        cancelText="Close"
        okButtonProps={{ disabled: !report.data }}
        onOk={() => void copy()}
        onCancel={() => setOpen(false)}
        destroyOnHidden
      >
        <p>No names, files or addresses are in this report. This is everything that is copied:</p>
        {blocked && (
          <Alert type="warning" showIcon title="Copying was blocked. The text is selected: press ⌘C or Ctrl+C." />
        )}
        {report.isPending && <Skeleton active />}
        {report.isError && <Alert type="error" showIcon title={report.error.message} />}
        {report.data && <pre ref={text} className="set-report" tabIndex={0} aria-label="Report text">{report.data}</pre>}
      </Modal>
    </>
  );
}
