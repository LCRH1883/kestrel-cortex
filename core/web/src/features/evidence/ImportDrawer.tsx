import { UploadOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Drawer, Form, Input, Select, Upload } from "antd";
import type { UploadFile } from "antd";
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { useMatch, useNavigate } from "react-router-dom";
import { api, csrfHeader, type ImportResponse, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { StatusDot } from "./StatusDot";
import "./dense.css";

type Open = (proceeding?: string) => void;

/** Proceeding value meaning "no proceeding yet": the file waits in the Evidence Inbox. */
export const INBOX = "inbox";
const ImportContext = createContext<Open>(() => {});
export const useImportDrawer = () => useContext(ImportContext);

const METHODS = [
  { value: "disclosure", label: "List of documents / disclosure" },
  { value: "own_records", label: "Own records" },
  { value: "filed", label: "Filed in court" },
  { value: "third_party", label: "From a third party" },
  { value: "public", label: "Public source" },
  { value: "other", label: "Other" },
];

interface FileState {
  uid: string;
  name: string;
  requestId: string; // stable across retries so a retry never duplicates
  status: "waiting" | "uploading" | "done" | "error";
  progress: number;
  result?: ImportResponse;
  error?: string;
}

function newRequestId() {
  return crypto.randomUUID().replace(/-/g, "");
}

function send(file: File, fields: Record<string, string>, onProgress: (p: number) => void) {
  return new Promise<ImportResponse>((resolve, reject) => {
    const form = new FormData();
    form.append("file", file);
    Object.entries(fields).forEach(([k, v]) => v && form.append(k, v));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/imports");
    xhr.setRequestHeader("X-CSRFToken", csrfHeader());
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(Math.round((e.loaded / e.total) * 100));
    xhr.onload = () => {
      let body: { detail?: string } & Partial<ImportResponse> = {};
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        /* non-JSON */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as ImportResponse);
      else reject(new Error(body.detail ?? `Upload failed (${xhr.status})`));
    };
    xhr.onerror = () => reject(new Error("Network error: the file was not received. Retry is safe."));
    xhr.send(form);
  });
}

export function ImportProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [initial, setInitial] = useState<string | undefined>();
  const openDrawer = useCallback<Open>((p) => {
    setInitial(p);
    setOpen(true);
  }, []);
  return (
    <ImportContext.Provider value={openDrawer}>
      {children}
      {open && <ImportDrawer proceeding={initial} onClose={() => setOpen(false)} />}
    </ImportContext.Provider>
  );
}

function ImportDrawer({ proceeding, onClose }: { proceeding?: string; onClose: () => void }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const match = useMatch("/c/:code/*");
  const [form] = Form.useForm();
  const [files, setFiles] = useState<UploadFile[]>([]);
  const [states, setStates] = useState<Record<string, FileState>>({});
  const [busy, setBusy] = useState(false);
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const defaultCode = proceeding ?? match?.params.code;

  const update = (uid: string, patch: Partial<FileState>) =>
    setStates((s) => ({ ...s, [uid]: { ...s[uid], ...patch } }));

  async function uploadAll() {
    const values = await form.validateFields();
    setBusy(true);
    for (const f of files) {
      const current = states[f.uid];
      if (current?.status === "done") continue;
      const requestId = current?.requestId ?? newRequestId();
      update(f.uid, { uid: f.uid, name: f.name, requestId, status: "uploading", progress: 0, error: undefined });
      try {
        const result = await send(
          f.originFileObj as File,
          {
            proceeding: values.proceeding,
            request_id: requestId,
            method: values.method,
            received_from: values.received_from ?? "",
            received_on: values.received_on ?? "",
            conditions: values.conditions ?? "",
            title: files.length === 1 ? values.title ?? "" : "",
          },
          (progress) => update(f.uid, { progress }),
        );
        update(f.uid, { status: "done", progress: 100, result });
      } catch (e) {
        update(f.uid, { status: "error", error: (e as Error).message });
      }
    }
    setBusy(false);
    queryClient.invalidateQueries({ queryKey: ["evidence"] });
    queryClient.invalidateQueries({ queryKey: ["inbox"] });
  }

  const doneCount = Object.values(states).filter((s) => s.status === "done").length;
  const allDone = files.length > 0 && doneCount === files.length;
  const chosen: string | undefined = Form.useWatch("proceeding", form) ?? defaultCode;
  const toInbox = chosen === INBOX;
  /** An imported (or duplicate) item as a link: the Inbox, or the item in its proceeding's evidence list. */
  const importedLink = (r: ImportResponse, label: string) => {
    const code = r.proceeding ?? (toInbox ? undefined : chosen);
    const to = r.inbox || toInbox ? "/inbox" : code ? evidenceUrl(code, label) : undefined;
    const text = <span className="mono">{label}</span>;
    return to ? (
      <RefLink to={to} title={r.inbox || toInbox ? "Open the Inbox" : `Open ${label}`} onClick={onClose}>
        {text}
      </RefLink>
    ) : (
      text
    );
  };

  return (
    <Drawer
      open
      onClose={onClose}
      size={440}
      title="Import files"
      styles={{ body: { padding: "12px 16px" } }}
      extra={
        allDone ? (
          <Button
            type="primary"
            size="small"
            onClick={() => {
              onClose();
              navigate(toInbox ? "/inbox" : `/c/${chosen}/evidence`);
            }}
          >
            {toInbox ? "View in Inbox" : "View in evidence list"}
          </Button>
        ) : (
          <Button type="primary" size="small" onClick={uploadAll} loading={busy} disabled={files.length === 0}>
            Import {files.length || ""} file{files.length === 1 ? "" : "s"}
          </Button>
        )
      }
    >
      <Form
        form={form}
        layout="vertical"
        requiredMark="optional"
        className="import-form"
        initialValues={{ proceeding: defaultCode, method: "own_records" }}
      >
        <Upload.Dragger
          className="import-drop"
          multiple
          fileList={files}
          beforeUpload={() => false}
          onChange={({ fileList }) => setFiles(fileList)}
          showUploadList={false}
          disabled={busy}
        >
          <span className="import-drop__line">
            <UploadOutlined aria-hidden />
            <span>
              Drop files here, or <span style={{ color: "var(--c-accent)" }}>choose files</span>
            </span>
          </span>
          <span className="note" style={{ display: "block", margin: 0 }}>
            PDF, Word, HTML, Markdown, images and saved email. Originals are stored read-only.
          </span>
        </Upload.Dragger>

        {files.length > 0 && (
          <ul aria-label="Files to import" className="import-files">
            {files.map((f) => {
              const s = states[f.uid];
              return (
                <li key={f.uid}>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" }}>
                      <span style={{ wordBreak: "break-all" }}>{f.name}</span>
                      {s?.status === "uploading" && (
                        <StatusDot tone="neutral">
                          <span className="num">{s.progress}%</span>
                        </StatusDot>
                      )}
                      {s?.status === "done" && s.result && (
                        <StatusDot tone="ok">
                          {s.result.replayed ? "Already imported as" : "Imported as"}{" "}
                          {importedLink(s.result, s.result.label)}
                          {s.result.inbox ? " · in the Inbox" : ""}
                        </StatusDot>
                      )}
                      {s?.status === "error" && <StatusDot tone="err">Not imported</StatusDot>}
                    </div>
                    {s?.error && <div className="note" style={{ color: "#cf222e" }}>{s.error}</div>}
                    {s?.result?.duplicate_of.length ? (
                      <div className="note" style={{ color: "#8a5a00" }}>
                        Identical bytes are already in this proceeding as{" "}
                        {s.result.duplicate_of.map((d, i) => (
                          <span key={d}>
                            {i > 0 && ", "}
                            {importedLink(s.result!, d)}
                          </span>
                        ))}
                        . This copy
                        was recorded as a separate acquisition.
                      </div>
                    ) : null}
                    {s?.result?.duplicate_elsewhere && (
                      <div className="note">
                        An identical file is already held elsewhere. This copy keeps its own source and permissions.
                      </div>
                    )}
                  </div>
                  {s?.status !== "done" && !busy && (
                    <Button
                      type="link"
                      size="small"
                      style={{ padding: 0, height: 20 }}
                      aria-label={`Remove ${f.name}`}
                      onClick={() => setFiles((fs) => fs.filter((x) => x.uid !== f.uid))}
                    >
                      Remove
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        <Form.Item
          name="proceeding"
          label="Use in proceeding"
          rules={[{ required: true, message: "Choose a proceeding, or the Inbox to decide later" }]}
          extra={
            toInbox
              ? "The files wait in the Evidence Inbox, visible in no proceeding, until you assign them there."
              : "Choosing a proceeding approves use of these copies in it."
          }
        >
          <Select
            disabled={busy || doneCount > 0}
            options={[
              { value: INBOX, label: "Inbox — decide later" },
              ...(proceedings.data ?? []).map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` })),
            ]}
          />
        </Form.Item>
        <Form.Item name="method" label="How was it obtained?">
          <Select options={METHODS} />
        </Form.Item>
        <Form.Item name="received_from" label="Received from">
          <Input placeholder="e.g. opposing counsel, own mailbox, court registry" />
        </Form.Item>
        <Form.Item name="received_on" label="Date received">
          <Input type="date" />
        </Form.Item>
        <Form.Item name="conditions" label="Restrictions or conditions">
          <Input.TextArea autoSize={{ minRows: 1, maxRows: 4 }} placeholder="e.g. produced under implied undertaking; use only in this proceeding" />
        </Form.Item>
        {files.length === 1 && (
          <Form.Item name="title" label="Title" tooltip="Defaults to the file name">
            <Input />
          </Form.Item>
        )}
      </Form>
      {Object.values(states).some((s) => s.status === "error") && !busy && (
        <Alert
          type="warning"
          showIcon
          title="Some files were not imported"
          description="Press Import again to retry them. Retrying never creates duplicates."
        />
      )}
    </Drawer>
  );
}
