import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Select, Switch, Table, Tooltip } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { StatusDot } from "../evidence/StatusDot";
import "../evidence/dense.css";
import { JOB_STATUS, type JobStatus, type ProcessingJob } from "./types";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

function when(s: string | null) {
  return formatDateTime(s, { fallback: "—" });
}

/** Processing Centre: text extraction/OCR jobs, scoped to the active Inbox scope. */
export function ProcessingTable({
  scope = "all",
  proceeding,
}: {
  scope?: "case" | "unassigned" | "all";
  proceeding?: string;
}) {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const [status, setStatus] = useState<JobStatus[]>([]);
  const [all, setAll] = useState(false);

  const params = new URLSearchParams();
  if (scope === "case" && proceeding) params.set("proceeding", proceeding);
  else if (scope === "unassigned") params.set("no_case", "1");
  if (status.length) params.set("status", status.join(","));
  if (all) params.set("all", "1");
  const jobs = useQuery({
    queryKey: ["processing-jobs", scope, proceeding ?? "", status, all],
    queryFn: () => api<ProcessingJob[]>(`processing-jobs?${params}`),
    refetchInterval: (q) => (q.state.data?.some((j) => ["queued", "running"].includes(j.status)) ? 3000 : false),
  });
  const retry = useMutation({
    mutationFn: (id: number) => api(`processing-jobs/${id}/retry`, { method: "POST" }),
    onSuccess: () => {
      message.success("Queued again");
      queryClient.invalidateQueries({ queryKey: ["processing-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  return (
    <>
      <Toolbar>
        <span style={{ fontWeight: 600 }}>Processing jobs</span>
        <span className="muted num" style={{ fontSize: 12 }}>
          {jobs.data ? `${jobs.data.length} job(s)` : ""}
        </span>
        <span style={{ flex: 1 }} />
        <Select
          size="small"
          mode="multiple"
          allowClear
          aria-label="Filter by job status"
          placeholder="Any status"
          style={{ minWidth: 200 }}
          value={status}
          onChange={setStatus}
          options={JOB_STATUS.map((s) => ({ value: s.value, label: s.label }))}
        />
        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12 }}>
          <Switch size="small" checked={all} onChange={setAll} aria-label="Show earlier attempts" />
          Show earlier attempts
        </label>
      </Toolbar>
      <p className="note" style={{ margin: 0, padding: "4px 12px", borderBottom: "1px solid var(--c-line)" }}>
        Processing is separate from review: a file can be sorted while its text is still failing, and the other way
        round.
      </p>
      <div className="dense-table">
        <Table<ProcessingJob>
          rowKey="id"
          size="small"
          loading={jobs.isPending}
          dataSource={jobs.data ?? []}
          pagination={{ pageSize: 100, hideOnSinglePage: true, size: "small" }}
          tableLayout="fixed"
          sticky
          scroll={{ x: 900 }}
          columns={[
            { title: "Label", dataIndex: "label", width: 88, render: (v) => <span className="mono">{v}</span> },
            {
              title: "File",
              render: (_, r) => (
                <span className="cell-ellipsis" title={`${r.title}\nv${r.version} · ${r.original_name}`}>
                  {r.title} <span className="muted">· v{r.version} · {r.original_name}</span>
                </span>
              ),
            },
            {
              title: "Status",
              dataIndex: "status",
              width: 100,
              render: (v: JobStatus) => {
                const s = JOB_STATUS.find((x) => x.value === v);
                return <StatusDot tone={s?.tone ?? "neutral"}>{s?.label ?? v}</StatusDot>;
              },
            },
            {
              title: "Problem",
              width: 260,
              render: (_, r) =>
                r.error ? (
                  <Tooltip title={`${r.failed_step ? `${r.failed_step}: ` : ""}${r.error}`}>
                    <span className="cell-ellipsis" style={{ fontSize: 12, color: r.status === "blocked" ? "var(--c-text-3)" : "#8a5a00" }}>
                      {r.failed_step ? `${r.failed_step}: ` : ""}
                      {r.error}
                    </span>
                  </Tooltip>
                ) : (
                  ""
                ),
            },
            {
              title: "Run",
              width: 90,
              render: (_, r) => (
                <span className="num">
                  #{r.generation}
                  {r.attempts > 1 ? ` · ${r.attempts} tries` : ""}
                </span>
              ),
            },
            { title: "Queued", dataIndex: "queued_at", width: 130, render: (v) => <span className="num">{when(v)}</span> },
            { title: "Finished", dataIndex: "finished_at", width: 130, render: (v) => <span className="num">{when(v)}</span> },
            {
              title: "",
              width: 64,
              render: (_, r) =>
                r.can_retry && (
                  <Button
                    type="link"
                    size="small"
                    style={{ padding: 0, height: 20 }}
                    aria-label={`Retry ${r.label}`}
                    loading={retry.isPending && retry.variables === r.id}
                    onClick={() => retry.mutate(r.id)}
                  >
                    Retry
                  </Button>
                ),
            },
          ]}
        />
      </div>
    </>
  );
}
