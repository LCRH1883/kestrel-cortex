import { UploadOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Drawer, Form, Input, Select } from "antd";
import type { UploadFile } from "antd";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useMatch, useNavigate } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { StatusDot } from "./StatusDot";
import { importQueue, newRequestId, resultArea, type FileAs, type FileState } from "./importQueue";
import { INBOX, METHODS, sendImport as send, toUploadFiles } from "./importUpload";
import { DropTargetContext, currentTarget, type DropTargetRef, type DropTargetRegistry } from "./fileDropTarget";
import type { WebArchive } from "./webArchive";
import { AddWindow } from "../add/AddWindow";
import type { GuessAddDestination } from "../add/addRouting";
import "./dense.css";
import "../add/add.css";

type Open = (proceeding?: string) => void;

export { INBOX };
const ImportContext = createContext<Open>(() => {});
export const useImportDrawer = () => useContext(ImportContext);

function isInsideLocalDropZone(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;
  return Boolean(target.closest(".ant-upload-drag, .ant-upload-wrapper, [data-drop-zone]"));
}

export function ImportProvider({ children, guessProductDestination }: {
  children: ReactNode;
  guessProductDestination?: GuessAddDestination;
}) {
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
        <div aria-hidden className="add-over">
          <div className="add-over-box">
            <UploadOutlined />
            <div className="add-over-title">{overlay?.title ?? "Drop files to add"}</div>
            <div className="add-quiet">
              {overlay ? overlay.detail : "Files open in the Add window, where you can check where each one goes."}
            </div>
          </div>
        </div>
      )}
      {open && (
        <AddWindow
          proceeding={initial}
          initialFiles={droppedFiles}
          guessProductDestination={guessProductDestination}
          onConsumeInitialFiles={() => setDroppedFiles([])}
          onClose={handleClose}
        />
      )}
    </ImportContext.Provider>
    </DropTargetContext.Provider>
  );
}

/** A web page kept with the bookmark (ArchivePage): check where it came from, then add it as evidence. */
export function ImportDrawer({ archive, onClose }: { archive: WebArchive; onClose: () => void }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const match = useMatch("/c/:code/*");
  const [form] = Form.useForm();
  const [files] = useState<UploadFile[]>(() => toUploadFiles([archive.file]));
  const [states, setStates] = useState<Record<string, FileState>>({});
  const [busy, setBusy] = useState(false);
  const [markup, setMarkup] = useState<string>();
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const defaultCode = match?.params.code ?? INBOX;

  const update = (uid: string, state: FileState) =>
    setStates((s) => ({ ...s, [uid]: state }));

  const { pending, hasErrors, lockDestination, destination } = importQueue(files, states, "evidence");
  const chosen: string = Form.useWatch("proceeding", form) ?? defaultCode;
  const toInbox = chosen === INBOX;
  const allDone = files.length > 0 && !busy && !pending.size;
  const uploading = useRef(false);
  // The files added from one drawer are one upload: a view tab in Evidence › Files.
  const [batch] = useState(newRequestId);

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
              batch,
              check_duplicate: confirmUid ? "" : "true",
              method: values.method,
              received_from: values.received_from ?? "",
              received_on: values.received_on ?? "",
              conditions: values.conditions ?? "",
              title: values.title ?? "",
              placed_in: "",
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
      title="Archive to evidence"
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
          proceeding: defaultCode, method: "other",
          title: archive.title,
          received_from: archive.url.length <= 200 ? archive.url : archive.host.slice(0, 200),
          received_on: archive.time.slice(0, 10),
          conditions: `Browser HTML snapshot · ${archive.time} (browser clock)\n${archive.url}`,
        }}
      >
        <Alert
          type="info"
          title={archive.host}
          description={
            <div className="add-archive-text">
              <bdi>{archive.url}</bdi>
              <p>Captured {archive.time} (browser clock)</p>
              Check for private links and hidden content. This HTML snapshot may omit images,
              formatting, forms, frames and media. The source page can supply or change its contents.
              <details onToggle={e => {
                if (e.currentTarget.open && !markup) void archive.file.text().then(setMarkup);
              }}>
                <summary>Inspect HTML before import</summary>
                {markup && <Input.TextArea aria-label="Snapshot HTML" readOnly spellCheck={false} rows={8} value={markup} />}
              </details>
            </div>
          }
        />
        <ul aria-label="Files to import" className="import-files">
          {files.map((f) => {
            const s = states[f.uid];
            const result = s?.status === "done" ? s.result : undefined;
            const area = result ? resultArea(result, "evidence") : "evidence";
            return (
              <li key={f.uid}>
                <div className="add-file-main">
                  <div className="add-file-name">{f.name}</div>
                  {s?.status === "uploading" && (
                    <StatusDot tone="neutral"><span className="num">{s.progress}%</span></StatusDot>
                  )}
                  {result && (
                    <StatusDot tone="ok">
                      {result.replayed ? "Already imported as" : "Imported as"} {importedLink(result.label, area)}
                      {" · "}{area === "correspondence" ? "Correspondence" : "Evidence"}{toInbox ? " inbox" : ""}
                    </StatusDot>
                  )}
                  {s?.status === "error" && (
                    <>
                      <StatusDot tone="err">Import unconfirmed</StatusDot>
                      <div className="add-quiet" role="alert">{s.error}</div>
                    </>
                  )}
                  {s?.status === "duplicate" && (
                    <div role="status">
                      Already in this case as{" "}
                      {s.labels.map((label, i) => <span key={label}>{i > 0 && ", "}{importedLink(label)}</span>)}. No new
                      item was added.{" "}
                      <Button size="small" disabled={busy} onClick={() => uploadAll(f.uid)}>Import separately</Button>
                    </div>
                  )}
                  {result?.duplicate_of?.length ? (
                    <div className="add-quiet">
                      Recorded separately from{" "}
                      {result.duplicate_of.map((l, i) => <span key={l}>{i > 0 && ", "}{importedLink(l, area)}</span>)}.
                    </div>
                  ) : null}
                  {result?.duplicate_elsewhere && (
                    <div className="add-quiet">
                      An identical file is already held elsewhere. This copy keeps its own source and permissions.
                    </div>
                  )}
                </div>
              </li>
            );
          })}
        </ul>

        <Form.Item
          name="proceeding"
          label="Save to"
          rules={[{ required: true, message: "Choose a case, or the Inbox to decide later" }]}
          extra={
            toInbox
              ? "It waits in the Inbox, in no case, until you assign it to one."
              : "Added to this case only. It is never shared with linked cases by itself."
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
        <Form.Item name="title" label="Title" tooltip="Defaults to the file name" preserve={false}>
          <Input maxLength={300} />
        </Form.Item>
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
