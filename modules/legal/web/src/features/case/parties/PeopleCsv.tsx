import { DownloadOutlined, UploadOutlined } from "@caseorg/ui/icons";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Modal } from "antd";
import { useRef, useState, type ReactNode } from "react";
import { ApiError, api, apiUrl } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { saveFile } from "@caseorg/core-web/features/downloads/saveFile";
import { readImportText } from "../../readImportText";

interface PlanRow {
  line: number;
  name: string;
  action: "create" | "update" | "same" | "error";
  notes: string[];
  add_roles: string[];
  add_emails: string[];
  add_phones: string[];
}

const ACTION: Record<PlanRow["action"], { tone: "info" | "ok" | "neutral" | "warn"; word: string }> = {
  create: { tone: "info", word: "New person" },
  update: { tone: "ok", word: "Matched, adds details" },
  same: { tone: "neutral", word: "Matched, no change" },
  error: { tone: "warn", word: "Left out" },
};

function changes(r: PlanRow): string {
  return [
    r.add_roles.length ? `roles: ${r.add_roles.join(", ")}` : "",
    r.add_emails.length ? `emails: ${r.add_emails.join(", ")}` : "",
    r.add_phones.length ? `phones: ${r.add_phones.join(", ")}` : "",
  ].filter(Boolean).join(" · ");
}

/** Parties as a CSV file: the menu entries that download them or import a file, and the dialog that previews an import. */
export function usePeopleCsv(code: string): { items: ContextMenuItem[]; dialog: ReactNode } {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [openFor, setOpenFor] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ text: string; rows: PlanRow[]; review_key: string } | null>(null);
  const rows = preview?.rows;
  const choice = useRef(0);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const path = `proceedings/${encodeURIComponent(code)}/people/import`;

  const download = () => saveFile(apiUrl(`proceedings/${encodeURIComponent(code)}/people.csv`));

  function close() {
    choice.current++;
    setOpenFor(null);
    setReading(false);
    setError(null);
    setPreview(null);
  }

  async function choose(file: File) {
    const request = ++choice.current;
    setError(null);
    setPreview(null);
    setReading(true);
    try {
      if (file.size > 2_000_002) throw new Error("Import up to 1 MB of UTF-8 text at a time.");
      const text = await readImportText(file);
      if (request !== choice.current) return;
      const res = await api<{ rows: PlanRow[]; review_key: string }>(path, {
        method: "POST", body: JSON.stringify({ csv: text }),
      });
      if (request === choice.current) setPreview({ text, ...res });
    } catch (err) {
      if (request === choice.current) setError(err instanceof Error ? err.message : "The file could not be read.");
    } finally {
      if (request === choice.current) setReading(false);
    }
  }

  async function importNow() {
    if (!preview?.review_key || openFor !== code || busy || reading) return;
    setBusy(true);
    try {
      const res = await api<{ created: number; updated: number; skipped: number }>(path, {
        method: "POST",
        body: JSON.stringify({ csv: preview.text, apply: true, review_key: preview.review_key }),
      });
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["case-parties", code] }),
        qc.invalidateQueries({ queryKey: ["proceedings"] }),
        qc.invalidateQueries({ queryKey: ["proceeding", code] }),
      ]);
      message.success(`Imported: ${res.created} new, ${res.updated} matched${res.skipped ? `, ${res.skipped} left out` : ""}.`);
      close();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) setPreview(null);
      setError(err instanceof ApiError ? err.message : "Couldn't import the file.");
    } finally {
      setBusy(false);
    }
  }

  const doable = (rows ?? []).filter((r) => r.action === "create" || r.action === "update").length;

  const items: ContextMenuItem[] = [
    { key: "csv-out", label: "Export CSV", icon: <DownloadOutlined />, onSelect: download },
    { key: "csv-in", label: "Import CSV…", icon: <UploadOutlined />, onSelect: () => { close(); setOpenFor(code); } },
  ];
  const dialog = (
      <Modal
        open={openFor === code}
        title="Import people from a CSV file"
        width={760}
        okText={doable ? `Import ${doable}` : "Import"}
        okButtonProps={{ disabled: !doable || !preview?.review_key || reading, loading: busy }}
        cancelButtonProps={{ disabled: busy }}
        onOk={importNow}
        onCancel={() => { if (!busy) close(); }}
        destroyOnHidden
      >
        <p className="muted">
          Use a name column. You can also include kind, short name, roles, emails and phones.
          Separate multiple entries with semicolons. Check each exact name match before importing.
          New roles start on the Neutral side.
        </p>
        <input
          type="file"
          accept=".csv,text/csv"
          aria-label="CSV file"
          disabled={busy}
          onClick={(e) => { e.currentTarget.value = ""; }}
          onChange={(e) => e.target.files?.[0] && choose(e.target.files[0])}
        />
        {reading && <p role="status">Checking the file…</p>}
        {error && <Alert type="error" showIcon title={error} className="case-alert" />}
        {rows?.length === 0 && <p role="status">No people found under the column headings.</p>}
        {rows && (
          <table className="pc-table" aria-label="What the import will do">
            <thead>
              <tr><th>Row</th><th>Name</th><th>What happens</th><th>Details</th></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.line} className={r.action === "error" ? "pc-row--error" : undefined}>
                  <td className="num"><span className="pc-row-word">Row </span>{r.line}</td>
                  <td>{r.name || "—"}</td>
                  <td><StatusChip tone={ACTION[r.action].tone}>{ACTION[r.action].word}</StatusChip></td>
                  <td>{[changes(r), ...r.notes].filter(Boolean).join(" ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Modal>
  );
  return { items, dialog };
}
