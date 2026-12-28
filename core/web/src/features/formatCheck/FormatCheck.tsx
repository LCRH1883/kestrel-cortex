import { useMutation } from "@tanstack/react-query";
import { Alert, App, Button, Modal, Upload } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { copyText } from "@caseorg/ui/menus/copy";
import { reportText, reportWords, type FormatReport, type ReportLine } from "./words";
import "./formatCheck.css";

interface Props {
  /** API path that checks one file and stores nothing. */
  path: string;
  accept: string;
  /** What to choose, e.g. "a bank statement (CSV, Excel or PDF)". */
  what: string;
  /** Match the buttons beside it. */
  size?: "small" | "middle";
}

/** One button that checks how a file would be read. The report names no one and quotes nothing, so it can be shared. */
export function FormatCheck({ size = "small", ...props }: Props) {
  const [open, setOpen] = useState(false);
  return <>
    <Button size={size} onClick={() => setOpen(true)}>Check a file</Button>
    {open && <CheckDialog {...props} close={() => setOpen(false)} />}
  </>;
}

function CheckDialog({ path, accept, what, close }: Omit<Props, "size"> & { close: () => void }) {
  const { message } = App.useApp();
  const check = useMutation({
    mutationFn: (file: File) => {
      const body = new FormData();
      body.append("file", file);
      return api<FormatReport>(path, { method: "POST", body });
    },
  });
  const report = check.data;
  return <Modal open title="Check a file" width={560} onCancel={close} footer={[
    report && <Button key="copy" onClick={() => copyText(message, reportText(report), "Report")}>Copy report</Button>,
    <Button key="close" type="primary" onClick={close}>Close</Button>,
  ]}>
    <p className="fc-note">
      Choose {what}. Nothing is imported or saved. The report has only counts, row numbers and reasons, so you can share it.
    </p>
    <Upload accept={accept} showUploadList={false} disabled={check.isPending}
      beforeUpload={(file) => { check.mutate(file); return false; }}>
      <Button loading={check.isPending}>{report ? "Choose another file" : "Choose file"}</Button>
    </Upload>
    <div aria-live="polite">
      {check.error && <Alert className="fc-alert" type="error" showIcon title={check.error.message} />}
      {report && !check.isPending && <Result report={report} />}
    </div>
  </Modal>;
}

function Result({ report }: { report: FormatReport }) {
  const words = reportWords(report);
  return <div className="fc-result">
    {words.problem && <Alert className="fc-alert" type="warning" showIcon title={words.problem} />}
    <div className="fc-summary">{words.layout && <span>{words.layout}</span>}<strong>{words.summary}</strong></div>
    <Lines title="Not understood" lines={words.unclear} />
    <Lines title="Skipped" lines={words.skipped} />
    {words.notes.map((note) => <p key={note} className="fc-note">{note}</p>)}
  </div>;
}

function Lines({ title, lines }: { title: string; lines: ReportLine[] }) {
  if (!lines.length) return null;
  return <section>
    <h3 className="fc-title">{title}</h3>
    <ul className="fc-lines">
      {lines.map((l) => <li key={l.label}>
        <span>{l.label}{l.where && <small>{l.where}</small>}</span>
        <span className="num">{l.count.toLocaleString("en-CA")}</span>
      </li>)}
    </ul>
  </section>;
}
