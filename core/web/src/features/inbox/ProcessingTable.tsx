import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { RecordTable } from "@caseorg/ui/lists/RecordTable";
import { useQuery } from "@tanstack/react-query";
import { Button, Checkbox, Tooltip } from "antd";
import type { ReactNode } from "react";
import { api } from "@caseorg/api-client/api";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { StatusDot } from "../evidence/StatusDot";
import "../evidence/dense.css";
import { JOB_STATUS, type JobStatus, type ProcessingJob } from "./types";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { useRetryJob } from "./useRetryJob";
import "./inboxRows.css";

function when(s: string | null) {
  return formatDateTime(s, { fallback: "—" });
}

/** Processing Centre: text extraction/OCR jobs, scoped to the active Inbox scope. */
export function ProcessingTable({
  scope = "all",
  proceeding,
  scopeMenu,
}: {
  scope?: "case" | "unassigned" | "all";
  proceeding?: string;
  /** Which cases to show. */
  scopeMenu?: ReactNode;
}) {
  const [status, setStatus] = useListSetting<JobStatus[]>("ProcessingTable:status", []);
  const [all, setAll] = useListSetting("ProcessingTable:all", false);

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
  const retry = useRetryJob();

  return (
    <>
      <div className="inbox-bar">
        <FilterBar label="Text reading job filters"
          fields={[{ key: "status", label: "Status", options: JOB_STATUS.map((s) => ({ value: s.value, label: s.label })) }]}
          value={{ status }} onChange={(next) => setStatus((next.status ?? []) as JobStatus[])}
          onClearAll={status.length ? () => setStatus([]) : undefined}
          trailing={<>
            <span className="inbox-bar-lead">
              {scopeMenu}
              <Checkbox checked={all} onChange={(e) => setAll(e.target.checked)}>Show earlier attempts</Checkbox>
            </span>
            <span className="muted num" role="status">{jobs.data ? `${jobs.data.length} ${jobs.data.length === 1 ? "job" : "jobs"}` : ""}</span>
          </>} />
      </div>
      <p className="inbox-notice">A file can be sorted while its text still fails to read, and the other way round.</p>
      <div className="dense-table">
        <RecordTable<ProcessingJob>
          listName="processing jobs"
          fields={{ File: r => [r.title, r.original_name].join(" "), Problem: r => r.error, Run: r => r.generation, Status: r => JOB_STATUS.find(s => s.value === r.status)?.label ?? r.status }}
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
                    <span className={`cell-ellipsis ${r.status === "blocked" ? "muted" : "inbox-cell-warn"}`}>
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
