import { CheckCircleFilled, ErrorIcon, ReloadOutlined, WarningFilled } from "@caseorg/ui/icons";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { useQuery } from "@tanstack/react-query";
import { Alert, Skeleton } from "antd";
import type { ReactNode } from "react";
import { api } from "@caseorg/api-client/api";
import { DamagedFiles } from "./DamagedFiles";
import { DiagnosticsReport } from "./DiagnosticsReport";
import { FileProblems } from "./FileProblems";

export interface DiagnosticsError {
  at: string;
  reference: string;
  kind: "server_error" | "database_unavailable";
  method: string;
  path: string;
  error: string;
  where: string;
}

export interface Diagnostics {
  database_ok: boolean;
  errors: DiagnosticsError[];
  restarts: { at: string; text: string }[];
}

export function useDiagnostics(enabled = true) {
  return useQuery({
    queryKey: ["settings", "diagnostics"],
    queryFn: () => api<Diagnostics>("settings/diagnostics"),
    enabled,
    refetchInterval: 10_000,
  });
}

const when = (iso: string) => formatDateTime(iso, { fallback: iso });
const count = (n: number, one: string) => `${n} ${n === 1 ? one : `${one}s`}`;

/** In words: what a logged error means. */
export const kindWords = (kind: DiagnosticsError["kind"]) =>
  kind === "database_unavailable" ? "Database was restarting" : "Something went wrong";

/** "3 restarts and 4 errors saved." */
export const diagnosticsLine = (d?: Diagnostics) =>
  d ? `${count(d.restarts.length, "restart")} and ${count(d.errors.length, "error")} saved.` : "What went wrong, and what was started again.";

/** Settings › Diagnostics: the errors the server saved, what the desktop app restarted by itself, and files with a problem. */
export function DiagnosticsCentre({ head }: { head: ReactNode }) {
  const q = useDiagnostics();
  if (q.isPending) return <>{head}<Skeleton active /></>;
  if (q.isError) return <>{head}<Alert type="error" showIcon title={q.error.message} /></>;
  const d = q.data;
  return (
    <>
      {head}
      <div className="set-report-line">
        <p className={`settings-status-line ${d.database_ok ? "settings-status-ok" : "settings-status-warn"}`} role="status">
          {d.database_ok ? <CheckCircleFilled aria-hidden /> : <WarningFilled aria-hidden />}
          Right now: the database is {d.database_ok ? "answering" : "not answering (restarting)"}.
        </p>
        <DiagnosticsReport />
      </div>
      <table className="set-table set-table--top" aria-label="Errors, restarts and files with a problem">
        <thead>
          <tr>
            <th>When</th>
            <th>What</th>
            <th>Where</th>
            <th>Reference</th>
          </tr>
        </thead>
        <tbody>
          <tr className="set-table-group"><th colSpan={4} scope="rowgroup">Errors <span className="num">{d.errors.length}</span></th></tr>
          {d.errors.length === 0 && <tr><td colSpan={4} className="muted">No errors saved.</td></tr>}
          {d.errors.map((e) => (
            <tr key={e.reference}>
              <td className="num set-nowrap">{when(e.at)}</td>
              <td><span className="set-mark-line"><ErrorIcon className="set-mark-bad" aria-hidden /> {kindWords(e.kind)}</span></td>
              <td className="mono set-where">
                {e.method} {e.path}
                {e.where ? ` · ${e.where}` : ""}
                {e.error ? ` · ${e.error}` : ""}
              </td>
              <td className="mono set-nowrap">{e.reference}</td>
            </tr>
          ))}
          <tr className="set-table-group"><th colSpan={4} scope="rowgroup">Restarts <span className="num">{d.restarts.length}</span></th></tr>
          {d.restarts.length === 0 && <tr><td colSpan={4} className="muted">Nothing has had to be restarted.</td></tr>}
          {d.restarts.map((r) => (
            <tr key={`${r.at}-${r.text}`}>
              <td className="num set-nowrap">{when(r.at)}</td>
              <td colSpan={3}><span className="set-mark-line"><ReloadOutlined aria-hidden /> {r.text}</span></td>
            </tr>
          ))}
          <DamagedFiles />
          <FileProblems />
        </tbody>
      </table>
      <p className="settings-note set-gap">
        If a message in the app shows a reference like E-…, find it here. The list never includes the contents of your files
        or notes.
      </p>
    </>
  );
}

export function DiagnosticsHow() {
  return (
    <>
      <p>
        The desktop app checks its database, local server and background worker every few seconds and starts again any that
        stopped. Each restart is listed here with how it stopped.
      </p>
      <p>
        When something goes wrong, the screen shows a plain message with a reference (E-…). The same reference is listed here
        with where it happened. The list never includes the contents of your files or notes.
      </p>
      <p>
        A file with a problem is listed with every place that uses it. Open its evidence entry to try reading it again.
      </p>
    </>
  );
}
