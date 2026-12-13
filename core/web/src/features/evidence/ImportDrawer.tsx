import { UploadOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Drawer, Form, Input, Radio, Select, Upload } from "antd";
import type { UploadFile } from "antd";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useLocation, useMatch, useNavigate } from "react-router-dom";
import { api, apiUrl, csrfHeader, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { StatusDot } from "./StatusDot";
import { importQueue, importResult, newRequestId, resultArea, type FileAs, type FileState, type ImportResult } from "./importQueue";
import { DropTargetContext, currentTarget, type DropTargetRef, type DropTargetRegistry } from "./fileDropTarget";
import { ArchiveButton } from "./ArchiveButton";
import type { WebArchive } from "./webArchive";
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

const MAIL_FILE = /\.(eml|msg|mbox)$/i;
const onCorrespondenceScreen = (path: string) => /^\/(c\/[^/]+\/)?(correspondence|letters)(\/|$)/.test(path);

function send(file: File, fields: Record<string, string>, onProgress: (p: number) => void) {
  return new Promise<ImportResult>((resolve, reject) => {
    const form = new FormData();
    form.append("file", file);
    Object.entries(fields).forEach(([k, v]) => v && form.append(k, v));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", apiUrl("imports"));
    xhr.responseType = "json";
    xhr.setRequestHeader("X-CSRFToken", csrfHeader());
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(Math.round((e.loaded / e.total) * 100));
    xhr.onload = () => {
      try {
        resolve(importResult(xhr.status, xhr.response));
      } catch (error) {
        reject(error);
      }
    };
    xhr.onerror = () => reject(new Error("Connection lost. Retry to check whether the file arrived."));
    xhr.send(form);
  });
}

function toUploadFiles(raw: File[]): UploadFile[] {
  return raw.map((file, idx) => ({
    uid: `drop-${Date.now()}-${idx}-${Math.random().toString(36).slice(2, 8)}`,
    name: file.name,
    size: file.size,
    type: file.type,
    originFileObj: file as UploadFile["originFileObj"],
  }));
}

function isInsideLocalDropZone(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;
  return Boolean(target.closest(".ant-upload-drag, .ant-upload-wrapper, [data-drop-zone]"));
}

export function ImportProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [initial, setInitial] = useState<string | undefined>();
  const [droppedFiles, setDroppedFiles] = useState<UploadFile[]>([]);
  const [draggingOver, setDraggingOver] = useState(false);
  const [overlay, setOverlay] = useState<{ title: string; detail?: string } | null>(null);
  const dragDepth = useRef(0);
  const targets = useRef<DropTargetRef[]>([]);
  const registry = useMemo<DropTargetRegistry>(
    () => ({
      push: (target) => {
        targets.current = [...targets.current, target];
        return () => {
          targets.current = targets.current.filter((t) => t !== target);
        };
      },
    }),
    [],
  );

  const openDrawer = useCallback<Open>((p) => {
    setInitial(p);
    setOpen(true);
  }, []);

  useEffect(() => {
    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");

    const onDragEnter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      if (isInsideLocalDropZone(e.target)) return;
      e.preventDefault();
      dragDepth.current += 1;
      const target = currentTarget(targets.current);
      setOverlay(target ? { title: target.title, detail: target.detail } : null);
      setDraggingOver(true);
    };
    const onDragOver = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      if (isInsideLocalDropZone(e.target)) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
    };
    const onDragLeave = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      if (isInsideLocalDropZone(e.target)) return;
      dragDepth.current = Math.max(0, dragDepth.current - 1);
      if (dragDepth.current === 0) setDraggingOver(false);
    };
    const onDrop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      dragDepth.current = 0;
      setDraggingOver(false);
      if (isInsideLocalDropZone(e.target)) return;
      e.preventDefault();
      const raw = Array.from(e.dataTransfer?.files ?? []);
      if (raw.length === 0) return;
      // A second drop belongs to the open drawer, even over its fields or backdrop.
      const target = open ? null : currentTarget(targets.current);
      if (target) {
        target.onFiles(raw);
        return;
      }
      setDroppedFiles((prev) => [...prev, ...toUploadFiles(raw)]);
      setOpen(true);
    };

    window.addEventListener("dragenter", onDragEnter);
    window.addEventListener("dragover", onDragOver);
    window.addEventListener("dragleave", onDragLeave);
    window.addEventListener("drop", onDrop);
    return () => {
      window.removeEventListener("dragenter", onDragEnter);
      window.removeEventListener("dragover", onDragOver);
      window.removeEventListener("dragleave", onDragLeave);
      window.removeEventListener("drop", onDrop);
    };
  }, [open]);

  const handleClose = useCallback(() => {
    setOpen(false);
    setInitial(undefined);
    setDroppedFiles([]);
  }, []);

  return (
    <DropTargetContext.Provider value={registry}>
    <ImportContext.Provider value={openDrawer}>
      {children}
      {draggingOver && !open && (
        <div
          aria-hidden
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 2000,
            background: "rgba(15, 23, 42, 0.45)",
            backdropFilter: "blur(2px)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            pointerEvents: "none",
          }}
        >
          <div
            style={{
              background: "var(--c-surface, #fff)",
              border: "2px dashed var(--c-accent, #1677ff)",
              borderRadius: 12,
              padding: "28px 40px",
              textAlign: "center",
              boxShadow: "0 12px 32px rgba(0, 0, 0, 0.25)",
            }}
          >
            <UploadOutlined style={{ fontSize: 32, color: "var(--c-accent, #1677ff)", marginBottom: 8 }} />
            <div style={{ fontSize: 16, fontWeight: 600 }}>{overlay?.title ?? "Drop files to import"}</div>
            <div className="note" style={{ marginTop: 4 }}>
              {overlay
                ? overlay.detail
                : "Files open in the Import drawer, where you choose evidence or correspondence and the case."}
            </div>
          </div>
        </div>
      )}
      {open && (
        <ImportDrawer
          proceeding={initial}
          initialFiles={droppedFiles}
          onConsumeInitialFiles={() => setDroppedFiles([])}
          onClose={handleClose}
        />
      )}
    </ImportContext.Provider>
    </DropTargetContext.Provider>
  );
}

export function ImportDrawer({
  archive,
  proceeding,
  initialFiles,
  onConsumeInitialFiles,
  onClose,
}: {
  archive?: WebArchive;
  proceeding?: string;
  initialFiles?: UploadFile[];
  onConsumeInitialFiles?: () => void;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const match = useMatch("/c/:code/*");
  const location = useLocation();
  const [form] = Form.useForm();
  const [files, setFiles] = useState<UploadFile[]>(() => archive ? toUploadFiles([archive.file]) : initialFiles ?? []);
  const [states, setStates] = useState<Record<string, FileState>>({});
  const [busy, setBusy] = useState(false);
  const [markup, setMarkup] = useState<string>();
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const defaultCode = proceeding ?? match?.params.code ?? INBOX;

  useEffect(() => {
    if (!initialFiles || initialFiles.length === 0) return;
    setFiles((prev) => {
      const seen = new Set(prev.map((f) => f.uid));
      const added = initialFiles.filter((f) => !seen.has(f.uid));
      return added.length > 0 ? [...prev, ...added] : prev;
    });
    onConsumeInitialFiles?.();
  }, [initialFiles, onConsumeInitialFiles]);

  const update = (uid: string, state: FileState) =>
    setStates((s) => ({ ...s, [uid]: state }));

  const fileAs: FileAs = Form.useWatch("file_as", form) ?? "evidence";
  const { pending, hasErrors, lockDestination, destination } = importQueue(files, states, fileAs);
  const chosen: string = Form.useWatch("proceeding", form) ?? defaultCode;
  const toInbox = chosen === INBOX;
  const allDone = files.length > 0 && !busy && !pending.size;
  const userChoice = useRef(false);
  const uploading = useRef(false);
  const allMail = files.length > 0 && files.every((f) => MAIL_FILE.test(f.name));
  useEffect(() => {
    if (!userChoice.current && !busy && !lockDestination) {
      form.setFieldValue("file_as", onCorrespondenceScreen(location.pathname) || allMail ? "correspondence" : "evidence");
    }
  }, [allMail, location.pathname, form, busy, lockDestination]);

  async function uploadAll(confirmUid?: string) {
    if (uploading.current) return;
    uploading.current = true;
    try {
      const values = await form.validateFields().catch(() => null);
      if (!values) return;
      setBusy(true);
      for (const f of files) {
        if (confirmUid ? confirmUid !== f.uid : !pending.has(f.uid)) continue;
        const requestId = states[f.uid]?.requestId ?? newRequestId();
        const onProgress = (progress: number) => update(f.uid, { requestId, status: "uploading", progress });
        onProgress(0);
        try {
          const result = await send(
            f.originFileObj as File,
            {
              proceeding: values.proceeding,
              request_id: requestId,
              check_duplicate: confirmUid ? "" : "true",
              method: values.method,
              received_from: values.received_from ?? "",
              received_on: values.received_on ?? "",
              conditions: values.conditions ?? "",
              title: files.length === 1 ? values.title ?? "" : "",
              placed_in: values.file_as === "correspondence" ? "correspondence" : "",
            },
            onProgress,
          );
          update(f.uid, { requestId, ...result });
        } catch (e) {
          update(f.uid, { requestId, status: "error", error: (e as Error).message });
        }
      }
      queryClient.invalidateQueries({ queryKey: ["evidence"] });
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
      queryClient.invalidateQueries({ queryKey: ["correspondence"] });
      queryClient.invalidateQueries({ queryKey: ["case-correspondence"] });
    } finally {
      uploading.current = false;
      setBusy(false);
    }
  }

  function destinationUrl(area: FileAs, label?: string) {
    if (area === "correspondence") return toInbox ? "/correspondence/inbox?mail_folder=all" : `/c/${chosen}/correspondence`;
    if (toInbox) return "/inbox";
    return label ? evidenceUrl(chosen, label) : `/c/${chosen}/evidence`;
  }

  function importedLink(label: string, area: FileAs = "evidence") {
    const text = <span className="mono">{label}</span>;
    return busy ? text : (
      <RefLink to={destinationUrl(area, label)} title={toInbox ? "Open the Inbox" : `Open ${label}`} onClick={onClose}>
        {text}
      </RefLink>
    );
  }

  return (
    <Drawer
      open
      onClose={busy ? undefined : onClose}
      closable={!busy}
      size={440}
      title={archive ? "Archive to evidence" : "Import files"}
      styles={{ body: { padding: "12px 16px" } }}
      extra={
        allDone && destination ? (
          <Button
            type="primary"
            size="small"
            onClick={() => {
              onClose();
              navigate(destinationUrl(destination));
            }}
          >
            {destination === "correspondence"
              ? toInbox ? "View in Correspondence inbox" : "View in Correspondence"
              : toInbox ? "View in Inbox" : "View in evidence list"}
          </Button>
        ) : allDone ? (
          <Button size="small" onClick={onClose}>Close</Button>
        ) : (
          <Button type="primary" size="small" onClick={() => uploadAll()} loading={busy} disabled={!pending.size}>
            {busy ? "Importing…" : pending.size ? `Import ${pending.size} file${pending.size === 1 ? "" : "s"}` : "Import"}
          </Button>
        )
      }
    >
      <Form
        form={form}
        layout="vertical"
        disabled={busy}
        requiredMark="optional"
        className="import-form"
        initialValues={{
          proceeding: defaultCode, method: archive ? "other" : "own_records", file_as: "evidence",
          ...(archive && {
            title: archive.title,
            received_from: archive.url.length <= 200 ? archive.url : archive.host.slice(0, 200),
            received_on: archive.time.slice(0, 10),
            conditions: `Browser HTML snapshot · ${archive.time} (browser clock)\n${archive.url}`,
          }),
        }}
      >
        {archive ? (
          <Alert
            type="info"
            title={archive.host}
            description={
              <div style={{ overflowWrap: "anywhere" }}>
                <bdi>{archive.url}</bdi>
                <p>Captured {archive.time} (browser clock)</p>
                Check for private links and hidden content. This HTML snapshot may omit images,
                formatting, forms, frames and media. The source page can supply or change its contents.
                <details onToggle={e => {
                  if (e.currentTarget.open && !markup) void archive.file.text().then(setMarkup);
                }}>
                  <summary style={{ cursor: "pointer" }}>Inspect HTML before import</summary>
                  {markup && <Input.TextArea aria-label="Snapshot HTML" readOnly spellCheck={false} rows={8} value={markup} />}
                </details>
              </div>
            }
          />
        ) : (
          <>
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
                PDF, Word, Excel (.xlsx), CSV, HTML, Markdown, images and saved email. Originals are stored read-only.
              </span>
            </Upload.Dragger>
            <ArchiveButton />
          </>
        )}

        {files.length > 0 && (
          <ul aria-label="Files to import" className="import-files">
            {files.map((f) => {
              const s = states[f.uid];
              const result = s?.status === "done" ? s.result : undefined;
              const area = result ? resultArea(result, fileAs) : "evidence";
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
                      {result && (
                        <StatusDot tone="ok">
                          {result.replayed ? "Already imported as" : "Imported as"}{" "}
                          {importedLink(result.label, area)}
                          {" · "}{area === "correspondence" ? "Correspondence" : "Evidence"}{toInbox ? " inbox" : ""}
                        </StatusDot>
                      )}
                      {s?.status === "error" && <StatusDot tone="err">Import unconfirmed</StatusDot>}
                    </div>
                    {s?.status === "error" && <div className="note" role="alert">{s.error}</div>}
                    {s?.status === "duplicate" && (
                      <div role="status">
                        <div>
                          Already in this case as{" "}
                          {s.labels.map((label, i) => <span key={label}>{i > 0 && ", "}{importedLink(label)}</span>)}.
                          {" "}No new item was added.
                        </div>
                        <Button size="small" disabled={busy} onClick={() => uploadAll(f.uid)}>
                          Import separately
                        </Button>
                      </div>
                    )}
                    {result?.duplicate_of?.length ? (
                      <div className="note">
                        Recorded separately from{" "}
                        {result.duplicate_of.map((d, i) => <span key={d}>{i > 0 && ", "}{importedLink(d, area)}</span>)}.
                      </div>
                    ) : null}
                    {result?.duplicate_elsewhere && (
                      <div className="note">
                        An identical file is already held elsewhere. This copy keeps its own source and permissions.
                      </div>
                    )}
                  </div>
                  {!archive && s?.status !== "done" && !busy && (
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
          name="file_as"
          hidden={!!archive}
          label="File as"
          extra={
            fileAs === "correspondence"
              ? "Emails, letters and other correspondence. Not evidence: you can make an evidence copy later."
              : "Evidence for the case. Emails (.eml, .msg, .mbox) always go to Correspondence; make an evidence copy there."
          }
        >
          <Radio.Group onChange={() => { userChoice.current = true; }} disabled={busy || lockDestination} optionType="button" buttonStyle="solid" size="small">
            <Radio.Button value="correspondence">Correspondence</Radio.Button>
            <Radio.Button value="evidence">Evidence</Radio.Button>
          </Radio.Group>
        </Form.Item>
        <Form.Item
          name="proceeding"
          label="Use in proceeding"
          rules={[{ required: true, message: "Choose a proceeding, or the Inbox to decide later" }]}
          extra={
            toInbox
              ? fileAs === "correspondence"
                ? "The files wait in the Correspondence inbox, in no case, until you sort them to one."
                : "The files wait in the Evidence Inbox, visible in no proceeding, until you assign them there."
              : "Assigned only to this proceeding — never shared with linked cases automatically."
          }
        >
          <Select
            disabled={busy || lockDestination}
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
          <Input maxLength={200} placeholder="Who provided the evidence" />
        </Form.Item>
        <Form.Item name="received_on" label="Date received">
          <Input type="date" />
        </Form.Item>
        <Form.Item name="conditions" label="Restrictions or conditions">
          <Input.TextArea autoSize={{ minRows: 1, maxRows: 4 }} placeholder="Restrictions on use or disclosure" />
        </Form.Item>
        {files.length === 1 && (
          <Form.Item name="title" label="Title" tooltip="Defaults to the file name" preserve={false}>
            <Input maxLength={300} />
          </Form.Item>
        )}
      </Form>
      {hasErrors && !busy && (
        <Alert
          type="warning"
          showIcon
          title="Check the files marked with an error"
          description="Press Import to retry unfinished files in the same destination. Files already saved won’t be added twice."
        />
      )}
    </Drawer>
  );
}
