import { useQuery } from "@tanstack/react-query";
import { Alert, Skeleton, Table } from "antd";
import { api } from "@caseorg/api-client/api";
import { PanelSection } from "@caseorg/ui/shell/parts";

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

const when = (iso: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
};

/** In words: what a logged error means. */
export const kindWords = (kind: DiagnosticsError["kind"]) =>
  kind === "database_unavailable" ? "Database was restarting" : "Something went wrong";

/** Settings › Diagnostics: what the desktop app restarted by itself, and the errors the server saved. */
export function DiagnosticsCentre() {
  const q = useDiagnostics();
  if (q.isPending) return <Skeleton active style={{ padding: 16 }} />;
  if (q.isError) return <Alert style={{ margin: 16 }} type="error" showIcon title={q.error.message} />;
  const d = q.data;
  return (
    <div style={{ padding: "0 16px 16px" }}>
      <PanelSection title="Now">
        <p style={{ margin: 0 }}>
          Database: <strong>{d.database_ok ? "answering" : "not answering (restarting)"}</strong>
        </p>
      </PanelSection>
      <PanelSection title={`Restarts (${d.restarts.length})`}>
        {d.restarts.length === 0 ? (
          <p className="muted" style={{ margin: 0 }}>
            Nothing has had to be restarted.
          </p>
        ) : (
          <Table
            size="small"
            rowKey={(r) => `${r.at}-${r.text}`}
            pagination={false}
            dataSource={d.restarts}
            columns={[
              { title: "When", dataIndex: "at", width: 190, render: (v: string) => <span className="num">{when(v)}</span> },
              { title: "What happened", dataIndex: "text" },
            ]}
          />
        )}
      </PanelSection>
      <PanelSection title={`Errors (${d.errors.length})`}>
        {d.errors.length === 0 ? (
          <p className="muted" style={{ margin: 0 }}>
            No errors saved.
          </p>
        ) : (
          <Table
            size="small"
            rowKey="reference"
            pagination={false}
            dataSource={d.errors}
            columns={[
              { title: "When", dataIndex: "at", width: 190, render: (v: string) => <span className="num">{when(v)}</span> },
              { title: "What", dataIndex: "kind", width: 190, render: kindWords },
              {
                title: "Where",
                key: "where",
                render: (_, r) => (
                  <span className="mono" style={{ fontSize: 12 }}>
                    {r.method} {r.path}
                    {r.where ? ` · ${r.where}` : ""}
                    {r.error ? ` · ${r.error}` : ""}
                  </span>
                ),
              },
              { title: "Reference", dataIndex: "reference", width: 170, render: (v: string) => <span className="mono">{v}</span> },
            ]}
          />
        )}
      </PanelSection>
    </div>
  );
}

export function DiagnosticsRight() {
  return (
    <div style={{ padding: 16 }}>
      <p style={{ marginTop: 0 }}>
        The desktop app checks its database, local server and background worker every few seconds and starts again any
        that stopped. Each restart is listed here with how it stopped.
      </p>
      <p>
        When something goes wrong, the screen shows a plain message with a reference (E-…). The same reference is listed
        here with where it happened. The list never includes the contents of your files or notes.
      </p>
    </div>
  );
}
