import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { RecordTable } from "@caseorg/ui/lists/RecordTable";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, Button, Input, Select } from "antd";
import { useId, useState, type ReactNode } from "react";
import { ApiError, api } from "@caseorg/api-client/api";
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
export function ActivityCentre({ head }: { head: ReactNode }) {
  const fid = useId();
  const [filters, setFilters] = useListSetting<ActivityFilters>("ActivitySection:filters", {});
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
      <>
        {head}
        <Alert type="info" showIcon title="Only staff can see the activity log." />
      </>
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
    <>
      {head}
      <div className="set-filters" role="group" aria-label="Filters">
        <div>
          <label htmlFor={`${fid}-case`} className="settings-field-label">Case</label>
          <Select id={`${fid}-case`} allowClear placeholder="Any case" value={filters.case}
            onChange={(v) => set("case", v)} options={(c?.cases ?? []).map((x) => ({ value: x, label: x }))} />
        </div>
        <div className="set-filters-wide">
          <label htmlFor={`${fid}-action`} className="settings-field-label">Action</label>
          <Select id={`${fid}-action`} allowClear showSearch optionFilterProp="label" placeholder="Any action"
            value={filters.action} onChange={(v) => set("action", v)} options={actionOptions} />
        </div>
        <div>
          <label htmlFor={`${fid}-person`} className="settings-field-label">Person</label>
          <Select id={`${fid}-person`} allowClear placeholder="Anyone" value={filters.person}
            onChange={(v) => set("person", v)} options={(c?.people ?? []).map((x) => ({ value: x, label: x }))} />
        </div>
        <div>
          <label htmlFor={`${fid}-from`} className="settings-field-label">From</label>
          <Input id={`${fid}-from`} type="date" value={filters.from ?? ""} onChange={(e) => set("from", e.target.value)} />
        </div>
        <div>
          <label htmlFor={`${fid}-to`} className="settings-field-label">To</label>
          <Input id={`${fid}-to`} type="date" value={filters.to ?? ""} onChange={(e) => set("to", e.target.value)} />
        </div>
        {filtered && <Button type="text" onClick={() => { setFilters({}); setPage(1); }}>Clear filters</Button>}
      </div>
      {list.error && <Alert type="error" showIcon title={list.error.message} />}
      <RecordTable<ActivityRow>
        listName="activity on this page"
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
          { title: "When", dataIndex: "at", width: 150, render: (v: string) => formatDateTime(v) },
          { title: "Who", width: 100, render: (_, r) => personWords(r) },
          { title: "What happened", dataIndex: "action_label", width: 210 },
          { title: "Case", dataIndex: "case", width: 70, render: (v: string | null) => v ?? "" },
          { title: "On", width: 150, render: (_, r) => <span className="mono">{targetWords(r)}</span> },
          {
            // A real width and one line per record: long details are cut short, with the full text on hover.
            title: "Details", width: 220, ellipsis: { showTitle: false },
            render: (_, r) => (
              <span title={[detailWords(r.detail), r.ip, r.user_agent].filter(Boolean).join(" · ") || undefined}>
                {detailWords(r.detail)}
              </span>
            ),
          },
        ]}
      />
    </>
  );
}

export function ActivityHow() {
  return (
    <>
        <p>
          The log keeps names, labels and numbers, never the text of your evidence, your reasons or any password or key.
        </p>
        <p>
          It is kept forever and cannot be edited or cleared, also not from the database. Backups include it.
        </p>
        <p>
          Hover over a row&rsquo;s details to see them in full, with the computer address and browser it came from, when there was one.
        </p>
      </>
  );
}
