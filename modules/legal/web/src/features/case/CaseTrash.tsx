import { DeleteOutlined } from "@caseorg/ui/icons";
import type { ItemColumn } from "@caseorg/core-web/features/things/ItemTable";
import "@caseorg/core-web/features/things/itemTable.css";
import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, Modal } from "antd";
import { useEffect, useId, useState } from "react";
import { api, ApiError } from "@caseorg/api-client/api";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import "./case.css";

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
  /** Items taken out of the case that wait in the Inbox. Until they are filed or deleted, the erase is refused. */
  waiting_in_inbox: number;
  filed_pleadings: number;
  frozen_binder_editions: number;
}

const enc = encodeURIComponent;
export const caseTrashKey = ["case-trash"];
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const when = (iso: string) => formatDate(iso);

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
      message.success(`${label} moved to Deleted cases. Restore it from All cases › Deleted cases.`);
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
      <p>
        The case and everything in it is hidden until you restore it from Deleted cases. Nothing is erased yet.
      </p>
      {error && <Alert type="error" showIcon title={error} className="case-alert" />}
      <label htmlFor={`${fid}-reason`} className="case-label">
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

  const columns: ItemColumn<DeletedCase>[] = [
    { key: "file", title: "Court file", width: 160, from: 600, render: (r) => r.court_file_number ? <span className="mono">{r.court_file_number}</span> : <span className="muted">Not filed</span> },
    { key: "when", title: "Deleted", width: 130, from: 480, render: (r) => when(r.trashed_at) },
    {
      key: "do", title: <span className="sr-only">Actions</span>, width: 180, render: (r) => (
        <span className="case-trash-do">
          <Button size="small" onClick={() => void restore(r)}>Restore</Button>
          <Button size="small" type="text" danger onClick={() => setErasing(r)}>Erase…</Button>
        </span>
      ),
    },
  ];
  const list = trash.isPending ? null : trash.isError ? (
    <p className="panel-hint">The deleted cases could not be loaded.</p>
  ) : rows.length === 0 ? (
    <EmptyState icon={<DeleteOutlined />} title="No deleted cases">A case you delete waits here until you restore it or erase it for good.</EmptyState>
  ) : (
    <table className="it case-trash" aria-label="Deleted cases">
      <thead><tr><th scope="col">Case</th>{columns.map((c) => <th key={c.key} scope="col" style={{ width: c.width }}>{c.title}</th>)}</tr></thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.code}>
            <td>
              <span className="it-name-text"><strong>{r.label}</strong>{r.reason && <span className="it-sub">{r.reason}</span>}</span>
            </td>
            {columns.map((c) => <td key={c.key}>{c.render(r)}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  );
  const erase = <EraseCaseModal row={erasing} onClose={() => setErasing(null)} />;
  // On the first screen, where there is no case yet, it is a part of the page and not a page of its own.
  if (hideWhenEmpty) return <section aria-label="Deleted cases"><h2 className="case-h">Deleted cases</h2>{list}{erase}</section>;
  return (
    <Workspace id="deleted-cases">
      <PageHeader title="Deleted cases" sub="Erasing a case makes a backup first" />
      <div className="it-scroll">{list}</div>
      {erase}
    </Workspace>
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
      okButtonProps={{ danger: true, disabled: !matches || !p || p.waiting_in_inbox > 0 }}
      confirmLoading={busy}
      onOk={submit}
      onCancel={onClose}
      destroyOnHidden
    >
      {preview.isError && <Alert type="error" showIcon title={(preview.error as Error).message} />}
      {preview.isPending && <p>Working out what this removes…</p>}
      {p && p.waiting_in_inbox > 0 && (
        <Alert type="warning" showIcon className="case-alert"
          title={`${plural(p.waiting_in_inbox, "item", "items")} taken out of this case ${p.waiting_in_inbox === 1 ? "is" : "are"} waiting in the Inbox`}
          description="Erasing the case would erase them too, so it can't be erased yet. File them in another case, or restore this case and file them back in it; you can then keep or delete them there." />
      )}
      {p && (
        <>
          <p>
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
            <details className="case-alert">
              <summary>Show every kind of record</summary>
              <ul className="case-kinds">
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
      {error && <Alert type="error" showIcon title={error} className="case-alert" />}
      <label htmlFor={`${fid}-confirm`} className="case-label">
        Type <strong>{row?.label}</strong> to confirm
      </label>
      <Input id={`${fid}-confirm`} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
    </Modal>
  );
}
