import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Drawer, Input, Modal, Space } from "antd";
import { useEffect, useId, useRef, useState } from "react";
import { api, apiUrl, ApiError, csrfHeader } from "@caseorg/api-client/api";
import { resetChatAccess } from "../chats/cache";
import { newRequestId } from "./importQueue";
import { TrashUses } from "./TrashUses";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { DeleteOutlined } from "@caseorg/ui/icons";
import { EmptyState, PanelSection } from "@caseorg/ui/shell/parts";
import "./evidence.css";

interface TrashRow {
  label: string;
  title: string;
  trashed_at: string;
  reason: string;
}

interface ErasePreview {
  label: string;
  counts: Record<string, number>;
  files: number;
  shared_files: number;
}

const enc = encodeURIComponent;

/** Plain names for the kinds of record an erase removes (the server sends model names). */
const KIND_NAMES: Record<string, string> = {
  "evidence items": "evidence items",
  "document versions": "file versions",
  acquisitions: "received copies",
  "case evidences": "links to cases",
  "use grants": "case permissions",
  "use grant changes": "permission history entries",
  "inbox entries": "Inbox entries",
  "extraction runs": "text extraction runs",
  "source blocks": "blocks of extracted text",
  renditions: "converted copies",
  anchors: "cited passages",
  "review decisions": "review decisions",
  "privilege assessments": "privilege assessments",
};
const trashKey = (code: string) => ["evidence-trash", code];

/** "Delete…": one confirm, then the item goes to the Trash (hidden in every case until restored). */
export function DeleteEvidenceModal({ code, label, onClose, onRemoved }: {
  code: string; label: string | null; onClose: () => void; onRemoved: (label: string) => void;
}) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setError(null);
  }, [label]);

  async function submit() {
    if (!label || busy) return;
    setBusy(true);
    setError(null);
    try {
      await api(`proceedings/${enc(code)}/evidence/${enc(label)}/trash`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      void resetChatAccess(qc);
      onRemoved(label);
      void qc.invalidateQueries({ queryKey: ["evidence-trash"] });
      message.success({ key: `trash-${label}`, content: `${label} moved to Trash. Restore it from Trash, beside the view tabs.` });
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't delete it.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={!!label}
      title={`Move ${label} to Trash?`}
      okText="Move to Trash"
      okButtonProps={{ danger: true }}
      confirmLoading={busy}
      onOk={submit}
      onCancel={() => { if (!busy) onClose(); }}
      cancelButtonProps={{ disabled: busy }}
      closable={!busy}
      destroyOnHidden
    >
      <p>This hides the item and its evidence links in <strong>every case</strong> until you restore it from Trash.
        To remove it from {code} only, cancel and use <strong>Move to</strong> instead.</p>
      {label && <TrashUses code={code} label={label} />}
      {error && <Alert type="error" showIcon title={error} />}
    </Modal>
  );
}

/** What is in the Trash: restore an item, or erase it for good after typing its label. */
export function TrashSection({ code }: { code: string }) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const trash = useQuery({ queryKey: trashKey(code), queryFn: () => api<TrashRow[]>(`proceedings/${enc(code)}/trash`) });
  const [erasing, setErasing] = useState<string | null>(null);
  const rows = trash.data ?? [];
  const [restoring, setRestoring] = useState<string | null>(null);
  if (trash.isError) return (
    <PanelSection title="Trash">
      <Alert type="error" title="Couldn’t load Trash" action={
        <Button size="small" loading={trash.isFetching} onClick={() => void trash.refetch()}>Retry</Button>
      } />
    </PanelSection>
  );
  if (rows.length === 0) return null;

  async function restore(label: string) {
    if (restoring) return;
    setRestoring(label);
    try {
      await api(`proceedings/${enc(code)}/trash/${enc(label)}/restore`, { method: "POST" });
      void resetChatAccess(qc);
      void qc.invalidateQueries({ queryKey: ["evidence"] });
      await qc.invalidateQueries({ queryKey: ["evidence-trash"] });
      message.success({ key: `trash-${label}`, content: `${label} restored` });
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Couldn't restore it.");
    } finally {
      setRestoring(null);
    }
  }

  return (
    <PanelSection title="Deleted files" count={rows.length}>
      {rows.map((r) => (
        <div key={r.label} role="group" aria-label={r.label} className="ev-record">
          <div><span className="mono">{r.label}</span> {r.title}</div>
          <span className="muted">{[`Deleted ${formatDate(r.trashed_at)}`, r.reason].filter(Boolean).join(" · ")}</span>
          <Space size={8}>
            <Button size="small" loading={restoring === r.label} disabled={!!restoring} onClick={() => void restore(r.label)}>
              Restore
            </Button>
            <Button size="small" type="text" danger disabled={!!restoring} onClick={() => setErasing(r.label)}>
              Erase…
            </Button>
          </Space>
        </div>
      ))}
      <EraseModal code={code} label={erasing} onClose={() => setErasing(null)} />
    </PanelSection>
  );
}

/** "Trash · N" at the end of the view tabs: opens the Trash list in a drawer. Hidden when Trash is empty. */
export function TrashButton({ code }: { code: string }) {
  const [open, setOpen] = useState(false);
  const trash = useQuery({ queryKey: trashKey(code), queryFn: () => api<TrashRow[]>(`proceedings/${enc(code)}/trash`) });
  const count = trash.data?.length ?? 0;
  if (!count && !trash.isError && !open) return null;
  return (
    <>
      <Button size="small" type="text" icon={<DeleteOutlined />} onClick={() => setOpen(true)} aria-haspopup="dialog">
        {trash.isError ? "Trash" : `Trash · ${count}`}
      </Button>
      <Drawer open={open} onClose={() => setOpen(false)} title="Trash" size={360} classNames={{ body: "ev-drawer" }}>
        <TrashSection code={code} />
        {!count && !trash.isError && <EmptyState title="Trash is empty" />}
      </Drawer>
    </>
  );
}

function EraseModal({ code, label, onClose }: { code: string; label: string | null; onClose: () => void }) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const fid = useId();
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const preview = useQuery({
    queryKey: ["evidence-erase", code, label],
    queryFn: () => api<ErasePreview>(`proceedings/${enc(code)}/trash/${enc(label!)}/erase`),
    enabled: !!label,
    retry: false,
  });
  useEffect(() => {
    setTyped("");
    setError(null);
  }, [label]);

  const canErase = !!label && typed.trim() === label && preview.isSuccess && !preview.isFetching;
  async function submit() {
    if (!label || !canErase || busy) return;
    setBusy(true);
    setError(null);
    try {
      await api(`proceedings/${enc(code)}/trash/${enc(label)}/erase`, {
        method: "POST",
        body: JSON.stringify({ confirm: typed.trim() }),
      });
      void qc.invalidateQueries({ queryKey: ["evidence-trash"] });
      message.success({ key: `trash-${label}`, content: `${label} erased` });
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't erase it.");
    } finally {
      setBusy(false);
    }
  }

  const p = preview.isSuccess ? preview.data : undefined;
  return (
    <Modal
      open={!!label}
      title={`Erase ${label} for good?`}
      okText="Erase for good"
      okButtonProps={{ danger: true, disabled: !canErase }}
      confirmLoading={busy}
      onOk={submit}
      onCancel={() => { if (!busy) onClose(); }}
      cancelButtonProps={{ disabled: busy }}
      closable={!busy}
      destroyOnHidden
    >
      {preview.isFetching && <p role="status">Checking which records would be removed…</p>}
      {preview.isError && <Alert type="error" showIcon title={preview.error.message} action={
        <Button size="small" onClick={() => void preview.refetch()}>Retry</Button>
      } />}
      {p && (
        <>
          <p>These records and files will be permanently erased.</p>
          <dl className="ev-erase-counts">
            {Object.entries(p.counts).map(([kind, n]) => (
              <div key={kind}>
                <dt>{KIND_NAMES[kind] ?? kind}</dt>
                <dd className="num">{n}</dd>
              </div>
            ))}
            <div><dt>Stored files</dt><dd className="num">{p.files}</dd></div>
          </dl>
          {p.shared_files > 0 && <p>Files shared with another item will be kept ({p.shared_files}).</p>}
          <p className="muted">
            Notes, arguments and court documents that referred to it stay, without the link. Backups made before now
            still contain it.
          </p>
        </>
      )}
      {error && <Alert type="error" showIcon title={error} />}
      <label htmlFor={`${fid}-confirm`} className="field-label">
        Type <span className="mono">{label}</span> to confirm
      </label>
      <Input id={`${fid}-confirm`} disabled={!p || busy} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
    </Modal>
  );
}

/** "Replace file…": choose a file; it becomes the item's new current version. The old version stays. */
/** `onReplaced` runs after a successful replacement (e.g. to refresh the screen that showed the file). */
export function useReplaceFile(code: string, onReplaced?: (label: string) => void) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const input = useRef<HTMLInputElement>(null);
  const target = useRef<string | null>(null);
  const inFlight = useRef(new Set<string>());

  async function upload(file: File, label: string) {
    if (inFlight.current.has(label)) return;
    inFlight.current.add(label);
    const form = new FormData();
    form.append("file", file);
    form.append("proceeding", code);
    form.append("attach_to", label);
    form.append("replace_file", "true");
    form.append("request_id", newRequestId());
    const key = `replace-${code}-${label}`;
    const hide = message.loading(`Replacing the file of ${label}…`, 0);
    try {
      const res = await fetch(apiUrl("imports"), {
        method: "POST",
        headers: { "X-CSRFToken": csrfHeader(), Accept: "application/json" },
        body: form,
        credentials: "same-origin",
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail ?? `Upload failed (${res.status})`);
      if (body.unchanged) {
        message.info({ key, content: `${label} already has this file as version ${body.version.number}. The current version is unchanged.` });
        return;
      }
      void qc.invalidateQueries({ queryKey: ["evidence", code] });
      void qc.invalidateQueries({ queryKey: ["uses", code, label] });
      onReplaced?.(label);
      message.success({
        key,
        content: body.replayed
          ? `${label} already has that file.`
          : `${label} now uses ${file.name} (version ${body.version.number}). Earlier versions are kept.`,
      });
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Couldn't replace the file.");
    } finally {
      inFlight.current.delete(label);
      hide();
    }
  }

  const element = (
    <input
      ref={input}
      type="file"
      hidden
      aria-label="Replacement file"
      onChange={(e) => {
        const f = e.target.files?.[0];
        if (f && target.current) void upload(f, target.current);
        e.target.value = "";
      }}
    />
  );
  return {
    element,
    choose: (label: string) => {
      if (inFlight.current.has(label)) {
        message.info(`A replacement for ${label} is already uploading.`);
        return;
      }
      target.current = label;
      input.current?.click();
    },
  };
}
