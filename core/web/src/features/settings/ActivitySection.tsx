import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, Button, Input, Select, Space, Table } from "antd";
import { useId, useState } from "react";
import { ApiError, api } from "@caseorg/api-client/api";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import {
  activityPath,
  detailWords,
  personWords,
  targetWords,
  type ActivityFilterChoices,
  type ActivityFilters,
  type ActivityPage,
  type ActivityRow,
} from "./activity";

const PAGE_SIZE = 50;

/**
 * Centre of Settings › Activity log: who did what, newest first, with filters (case, action, person, dates) and
 * pages. Read only: nothing here changes or removes a record; the log is kept forever. Staff only (the server says).
 */
export function ActivityCentre() {
  const fid = useId();
  const [filters, setFilters] = useState<ActivityFilters>({});
  const [page, setPage] = useState(1);
  const choices = useQuery({
    queryKey: ["settings", "activity", "filters"],
    queryFn: () => api<ActivityFilterChoices>("settings/activity/filters"),
    retry: false,
  });
  const list = useQuery({
    queryKey: ["settings", "activity", filters, page],
    queryFn: () => api<ActivityPage>(activityPath(filters, page, PAGE_SIZE)),
    placeholderData: keepPreviousData,
    retry: false,
  });
  const set = (key: keyof ActivityFilters, value: string | undefined) => {
    setFilters((f) => ({ ...f, [key]: value || undefined }));
    setPage(1);
  };

  if (list.error instanceof ApiError && list.error.status === 403) {
    return (
      <div className="settings-block">
        <Alert type="info" showIcon title="Only staff can see the activity log." />
      </div>
    );
  }
  const c = choices.data;
  const actionOptions = c
    ? [
        { label: "Kinds of action", options: c.areas.map((a) => ({ value: a.value, label: `${a.label} (all)` })) },
        { label: "One action", options: c.actions },
      ]
    : [];
  const filtered = Object.values(filters).some(Boolean);

  return (
    <div className="settings-block">
      <h2>Activity log</h2>
      <p className="settings-lead">
        Every sign-in, import, export, privilege or restriction change, AI request, backup, update and settings change,
        with who did it and when. Records are only ever added: none can be changed or removed, here or anywhere else.
      </p>
      <Space wrap style={{ marginBottom: 12 }} aria-label="Filters">
        <label htmlFor={`${fid}-case`} className="settings-field-label">Case</label>
        <Select id={`${fid}-case`} allowClear placeholder="Any case" style={{ width: 140 }} value={filters.case}
          onChange={(v) => set("case", v)} options={(c?.cases ?? []).map((x) => ({ value: x, label: x }))} />
        <label htmlFor={`${fid}-action`} className="settings-field-label">Action</label>
        <Select id={`${fid}-action`} allowClear showSearch optionFilterProp="label" placeholder="Any action"
          style={{ width: 280 }} value={filters.action} onChange={(v) => set("action", v)} options={actionOptions} />
        <label htmlFor={`${fid}-person`} className="settings-field-label">Person</label>
        <Select id={`${fid}-person`} allowClear placeholder="Anyone" style={{ width: 160 }} value={filters.person}
          onChange={(v) => set("person", v)} options={(c?.people ?? []).map((x) => ({ value: x, label: x }))} />
        <label htmlFor={`${fid}-from`} className="settings-field-label">From</label>
        <Input id={`${fid}-from`} type="date" style={{ width: 150 }} value={filters.from ?? ""}
          onChange={(e) => set("from", e.target.value)} />
        <label htmlFor={`${fid}-to`} className="settings-field-label">To</label>
        <Input id={`${fid}-to`} type="date" style={{ width: 150 }} value={filters.to ?? ""}
          onChange={(e) => set("to", e.target.value)} />
        {filtered && (
          <Button onClick={() => { setFilters({}); setPage(1); }}>Clear filters</Button>
        )}
      </Space>
      {list.error && <Alert type="error" showIcon title={list.error.message} />}
      <Table<ActivityRow>
        rowKey="id"
        size="small"
        loading={list.isFetching}
        dataSource={list.data?.results ?? []}
        tableLayout="fixed"
        scroll={{ x: 900 }}
        locale={{ emptyText: filtered ? "Nothing matches these filters." : "Nothing recorded yet." }}
        pagination={{
          current: list.data?.page ?? page,
          pageSize: PAGE_SIZE,
          total: list.data?.count ?? 0,
          showSizeChanger: false,
          size: "small",
          showTotal: (total) => `${total} ${total === 1 ? "record" : "records"}`,
          onChange: setPage,
        }}
        columns={[
          { title: "When", dataIndex: "at", width: 170, render: (v: string) => formatDateTime(v) },
          { title: "Who", width: 140, render: (_, r) => personWords(r) },
          { title: "What happened", dataIndex: "action_label", width: 260 },
          { title: "Case", dataIndex: "case", width: 80, render: (v: string | null) => v ?? "" },
          { title: "On", width: 180, render: (_, r) => <span className="mono">{targetWords(r)}</span> },
          {
            title: "Details",
            render: (_, r) => (
              <span title={[r.ip, r.user_agent].filter(Boolean).join(" · ") || undefined}>{detailWords(r.detail)}</span>
            ),
          },
        ]}
      />
    </div>
  );
}

export function ActivityRight() {
  return (
    <PanelSection title="About the activity log">
      <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: "19px", color: "var(--ink-muted)" }}>
        <p style={{ margin: "0 0 10px" }}>
          The log keeps names, labels and numbers, never the text of your evidence, your reasons or any password or key.
        </p>
        <p style={{ margin: "0 0 10px" }}>
          It is kept forever and cannot be edited or cleared, also not from the database. Backups include it.
        </p>
        <p style={{ margin: 0 }}>
          Hover over a row&rsquo;s details to see the computer address and browser it came from, when there was one.
        </p>
      </div>
    </PanelSection>
  );
}
