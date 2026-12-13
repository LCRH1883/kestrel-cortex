import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, Modal, Space } from "antd";
import { useEffect, useId, useState } from "react";
import { api, ApiError } from "@caseorg/api-client/api";
import { ListRow } from "@caseorg/ui/shell/parts";

interface DeletedCase {
  code: string;
  label: string;
  court_file_number: string;
  trashed_at: string;
  reason: string;
}

interface ErasePreview {
  code: string;
  label: string;
  counts: Record<string, number>;
  files: number;
  shared_items: number;
  filed_pleadings: number;
  frozen_binder_editions: number;
}

const enc = encodeURIComponent;
export const caseTrashKey = ["case-trash"];
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const when = (iso: string) =>
  new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });

/** Every list of cases (header switcher, All cases, home) reloads after a case leaves or comes back. */
async function refreshCases(qc: QueryClient, code: string) {
  await qc.invalidateQueries({ queryKey: ["proceedings"] });
  await qc.invalidateQueries({ queryKey: caseTrashKey });
  qc.removeQueries({ queryKey: ["proceeding", code] });
}

/** "Delete case…": one confirm, then the case goes to Deleted cases, hidden everywhere until restored. */
export function DeleteCaseModal({
  code,
  label,
  open,
  onClose,
  onDeleted,
}: {
  code: string;
  label: string;
  open: boolean;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const fid = useId();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setReason("");
    setError(null);
  }, [open, code]);

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      await api(`proceedings/${enc(code)}/move-to-trash`, { method: "POST", body: JSON.stringify({ reason: reason.trim() }) });
      await refreshCases(qc, code);
      message.success(`${label} moved to Deleted cases. Restore it from Case › Deleted cases.`);
      onClose();
      onDeleted();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't delete the case.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={open}
      title={`Delete ${label}?`}
      okText="Delete case"
      okButtonProps={{ danger: true }}
      confirmLoading={busy}
      onOk={submit}
      onCancel={onClose}
      destroyOnHidden
    >
      <p style={{ marginTop: 0 }}>
        The case and everything in it is hidden until you restore it from Deleted cases. Nothing is erased yet.
      </p>
      {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 12 }} />}
      <label htmlFor={`${fid}-reason`} style={{ display: "block", marginBottom: 4 }}>
        Reason (optional)
      </label>
      <Input id={`${fid}-reason`} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
    </Modal>
  );
}

/** The cases in the Trash: restore one, or erase it for good after typing its name. */
export function DeletedCases({ hideWhenEmpty = false }: { hideWhenEmpty?: boolean }) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const trash = useQuery({ queryKey: caseTrashKey, queryFn: () => api<DeletedCase[]>("case-trash") });
  const [erasing, setErasing] = useState<DeletedCase | null>(null);
  const rows = trash.data ?? [];
  if (hideWhenEmpty && rows.length === 0) return null;

  async function restore(row: DeletedCase) {
    try {
      await api(`case-trash/${enc(row.code)}/restore`, { method: "POST" });
      await refreshCases(qc, row.code);
      message.success(`${row.label} restored`);
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Couldn't restore the case.");
    }
  }

  return (
    <>
      <h1 className="case-title">Deleted cases</h1>
      <p className="case-sub">
        A deleted case stays here until you restore it or erase it for good. Erasing makes a backup first.
      </p>
      {trash.isPending ? null : trash.isError ? (
        <p className="case-missing">The deleted cases could not be loaded.</p>
      ) : rows.length === 0 ? (
        <p className="case-missing">No deleted cases.</p>
      ) : (
        <div className="case-all-list">
          {rows.map((r) => (
            <ListRow
              key={r.code}
              title={r.label}
              secondary={[r.court_file_number || "Not filed", `deleted ${when(r.trashed_at)}`, r.reason]
                .filter(Boolean)
                .join(" · ")}
              trailing={
                <Space size={8} onClick={(e) => e.stopPropagation()}>
                  <Button size="small" type="link" style={{ padding: 0 }} onClick={() => void restore(r)}>
                    Restore
                  </Button>
                  <Button size="small" type="link" danger style={{ padding: 0 }} onClick={() => setErasing(r)}>
                    Erase…
                  </Button>
                </Space>
              }
            />
          ))}
        </div>
      )}
      <EraseCaseModal row={erasing} onClose={() => setErasing(null)} />
    </>
  );
}

function EraseCaseModal({ row, onClose }: { row: DeletedCase | null; onClose: () => void }) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const fid = useId();
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const preview = useQuery({
    queryKey: ["case-erase", row?.code],
    queryFn: () => api<ErasePreview>(`case-trash/${enc(row!.code)}/erase`),
    enabled: !!row,
    retry: false,
    gcTime: 0,
  });
  useEffect(() => {
    setTyped("");
    setError(null);
  }, [row]);

  async function submit() {
    if (!row) return;
    setBusy(true);
    setError(null);
    try {
      await api(`case-trash/${enc(row.code)}/erase`, { method: "POST", body: JSON.stringify({ confirm: typed.trim() }) });
      await refreshCases(qc, row.code);
      message.success(`${row.label} erased. The backup made just before is in Settings › Backups.`);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't erase the case.");
    } finally {
      setBusy(false);
    }
  }

  const p = preview.data;
  const matches = !!row && (typed.trim() === row.label || typed.trim() === row.code);
  const counts = Object.entries(p?.counts ?? {}).sort((a, b) => b[1] - a[1]);
  const total = counts.reduce((n, [, c]) => n + c, 0);
  return (
    <Modal
      open={!!row}
      title={row ? `Erase ${row.label} for good?` : ""}
      okText="Erase for good"
      okButtonProps={{ danger: true, disabled: !matches || !p }}
      confirmLoading={busy}
      onOk={submit}
      onCancel={onClose}
      destroyOnHidden
    >
      {preview.isError && <Alert type="error" showIcon title={(preview.error as Error).message} />}
      {preview.isPending && <p style={{ marginTop: 0 }}>Working out what this removes…</p>}
      {p && (
        <>
          <p style={{ marginTop: 0 }}>
            This can't be undone. A backup of everything is made first; if it can't be made, nothing is erased.
          </p>
          <ul>
            {p.filed_pleadings > 0 && (
              <li>
                <strong>{plural(p.filed_pleadings, "filed pleading", "filed pleadings")}</strong> (court records)
              </li>
            )}
            {p.frozen_binder_editions > 0 && (
              <li>
                <strong>{plural(p.frozen_binder_editions, "frozen binder edition", "frozen binder editions")}</strong>
              </li>
            )}
            <li>
              <span className="num">{total}</span> records in the case, and{" "}
              {plural(p.files, "stored file", "stored files")}
            </li>
            {p.shared_items > 0 && (
              <li>
                {plural(p.shared_items, "evidence item is", "evidence items are")} also used in another case and{" "}
                {p.shared_items === 1 ? "stays" : "stay"} there
              </li>
            )}
          </ul>
          {counts.length > 0 && (
            <details style={{ marginBottom: 12 }}>
              <summary>Show every kind of record</summary>
              <ul style={{ maxHeight: 200, overflow: "auto", margin: "4px 0 0" }}>
                {counts.map(([kind, n]) => (
                  <li key={kind}>
                    <span className="num">{n}</span> {kind}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
      {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 12 }} />}
      <label htmlFor={`${fid}-confirm`} style={{ display: "block", marginBottom: 4 }}>
        Type <strong>{row?.label}</strong> to confirm
      </label>
      <Input id={`${fid}-confirm`} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
    </Modal>
  );
}
