import { LockOutlined } from "@caseorg/ui/icons";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Radio, Select, Skeleton } from "antd";
import { useEffect, useId, useMemo, useState } from "react";
import { api, ApiError } from "@caseorg/api-client/api";
import { gridApi, viewsKey } from "@caseorg/core-web/features/chronology/gridApi";
import { viewCounts } from "@caseorg/core-web/features/chronology/gridModel";
import { timelineUrl, type Timeline } from "@caseorg/core-web/features/chronology/types";
import { errorText, exKeys, pickApi } from "./api";
import { PrintShareHeader } from "./PrintShareTabs";
import { Problem } from "./Problem";
import {
  activeViewTab,
  buildRequest,
  COLUMN_LABEL,
  countLine,
  DEFAULT_COLUMNS,
  DEFAULT_OPTIONS,
  FORMAT_BADGE,
  omittedLine,
  OPTION_LABELS,
  reportInfo,
  type EventFilters,
  type ReportColumn,
  type ReportKind,
  type ReportOptions,
  type ReportPreview,
  viewTabs,
} from "./reportsApi";
import type { ExportSummary } from "./types";

const P = (code: string) => `proceedings/${encodeURIComponent(code)}/analysis`;

/** Centre: which events, who it is for, the options and a preview of the first page. */
export function ReportForm({
  code,
  kind,
  viewId,
  onMade,
  onView,
}: {
  code: string;
  kind: ReportKind;
  viewId?: number;
  onMade: (s: ExportSummary) => void;
  onView: (viewId: number | undefined) => void;
}) {
  const qc = useQueryClient();
  const ids = { issue: useId(), from: useId(), to: useId(), text: useId(), header: useId(), cols: useId() };
  const info = reportInfo(kind);
  const [audience, setAudience] = useState<"private" | "shareable">("private");
  const [filters, setFilters] = useState<EventFilters>({ view_id: viewId });
  const [options, setOptions] = useState<ReportOptions>({ ...DEFAULT_OPTIONS, columns: DEFAULT_COLUMNS[kind] });
  // The tabs: All events and the saved chronology views, counted as the grid counts them.
  const views = useQuery({ queryKey: viewsKey(code), queryFn: () => gridApi.views(code) });
  const url = timelineUrl(code);
  const timeline = useQuery({ queryKey: ["chronology", code, url], queryFn: () => api<Timeline>(url) });
  const counts = useMemo(
    () => (timeline.data ? viewCounts(views.data ?? [], timeline.data.events, code) : undefined),
    [views.data, timeline.data, code],
  );
  const tab = activeViewTab(filters.view_id, views.data);
  // A view deleted since the link was made falls back to All events.
  const chosen: EventFilters = tab === "all" ? { ...filters, view_id: undefined } : filters;
  const [request, setRequest] = useState(() => buildRequest(kind, audience, chosen, options));

  // Preview after a short pause, so typing does not send a request per key.
  useEffect(() => {
    const t = setTimeout(() => setRequest(buildRequest(kind, audience, chosen, options)), 350);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, audience, filters, options, tab]);

  const claims = useQuery({ queryKey: exKeys.picker(code, "claims"), queryFn: () => pickApi.claims(code) });
  const preview = useQuery({
    queryKey: ["analysis-reports", code, "preview", request],
    queryFn: () => api<ReportPreview>(`${P(code)}/reports/preview`, { method: "POST", body: JSON.stringify(request) }),
    placeholderData: keepPreviousData,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 1,
  });
  const make = useMutation({
    mutationFn: () =>
      api<ExportSummary>(`${P(code)}/exports`, {
        method: "POST",
        body: JSON.stringify(buildRequest(kind, audience, chosen, options)),
      }),
    onSuccess: (s) => {
      qc.invalidateQueries({ queryKey: exKeys.list(code) });
      onMade(s);
    },
  });
  const set = (patch: Partial<EventFilters>) => setFilters((f) => ({ ...f, ...patch }));
  const pickView = (key: string) => {
    const id = key === "all" ? undefined : Number(key);
    set({ view_id: id });
    onView(id);
  };
  const viewName = views.data?.find((v) => String(v.id) === tab)?.name;
  const opt = (patch: Partial<ReportOptions>) => setOptions((o) => ({ ...o, ...patch }));
  const p = preview.data;

  return (
    <div className="rp-form">
      <PrintShareHeader code={code} current="reports"
        actions={<Button type="primary" loading={make.isPending} onClick={() => make.mutate()}>Make report</Button>} />
      <div className="rp-head">
        <h2 className="rp-title">{info.label}</h2>
        {info.formats.map((f) => (
          <span key={f} className="file-tag">{FORMAT_BADGE[f]}</span>
        ))}
        <span className="rp-hint">{info.hint}</span>
      </div>
      {make.isError && <div className="ex-pad"><Problem>{errorText(make.error, "report")}</Problem></div>}
      <div className="rp-grid">
        <div className="rp-choices">
          <section className="rp-fld" aria-labelledby={ids.issue}>
            <h3 id={ids.issue}><span className="rp-n">1</span> Which events?</h3>
            <Select
              aria-label="Saved view"
              className="rp-wide"
              value={tab}
              onChange={pickView}
              options={viewTabs(views.data ?? [], counts, timeline.data?.events.length).map((t) => ({
                value: t.key,
                label: t.count == null ? t.label : `${t.label} (${t.count})`,
              }))}
            />
            {tab !== "all" ? (
              <p className="ex-hint">
                The events your saved view “{viewName}” shows in Chronology, in its order.
              </p>
            ) : (
              <>
                <Select
                  aria-label="Issue"
                  className="rp-wide"
                  value={filters.claim ?? ""}
                  onChange={(v) => set({ claim: v || undefined })}
                  options={[{ value: "", label: "Every issue" }, ...(claims.data ?? [])]}
                />
                <Select
                  aria-label="Kind of event"
                  className="rp-wide"
                  value={filters.kind ?? ""}
                  onChange={(v) => set({ kind: (v || undefined) as EventFilters["kind"] })}
                  options={[
                    { value: "", label: "Every kind" },
                    { value: "core", label: "Core events" },
                    { value: "context", label: "Context events" },
                  ]}
                />
                <div className="rp-dates">
                  <label htmlFor={ids.from}>From</label>
                  <Input id={ids.from} type="date" value={filters.date_from ?? ""} onChange={(e) => set({ date_from: e.target.value || undefined })} />
                  <label htmlFor={ids.to}>to</label>
                  <Input id={ids.to} type="date" value={filters.date_to ?? ""} onChange={(e) => set({ date_to: e.target.value || undefined })} />
                </div>
                <Input
                  id={ids.text}
                  aria-label="Words in the event"
                  placeholder="Words in the event or a name"
                  value={filters.text ?? ""}
                  onChange={(e) => set({ text: e.target.value })}
                />
              </>
            )}
            {p && <p className="rp-count" role="status">{countLine(p)}</p>}
          </section>

          <section className="rp-fld">
            <h3><span className="rp-n">2</span> Who is it for?</h3>
            <Radio.Group
              aria-label="Who is it for"
              value={audience}
              onChange={(e) => setAudience(e.target.value as "private" | "shareable")}
              options={[
                { value: "private", label: "Private" },
                { value: "shareable", label: "Shareable" },
              ]}
            />
            <p className="rp-lock"><LockOutlined aria-hidden /><span>
              {audience === "private"
                ? "Private: every page is marked “Private — do not distribute”."
                : p
                  ? omittedLine(p.omitted_count)
                  : "Shareable leaves out “not for court” items."}
            </span></p>
          </section>

          <section className="rp-fld">
            <h3><span className="rp-n">3</span> Options</h3>
            {OPTION_LABELS.filter((o) => !o.only || o.only.includes(kind)).map((o) => (
              <div key={o.key}>
                <Checkbox
                  checked={o.key === "include_notes" && audience === "shareable" ? false : options[o.key]}
                  disabled={o.key === "include_notes" && audience === "shareable"}
                  onChange={(e) => opt({ [o.key]: e.target.checked } as Partial<ReportOptions>)}
                >
                  {o.label}
                  {o.key === "include_notes" && audience === "shareable" && " (private only)"}
                </Checkbox>
              </div>
            ))}
            {DEFAULT_COLUMNS[kind] && (
              <>
                <label className="rp-lbl" htmlFor={ids.cols}>Columns</label>
                <Select
                  id={ids.cols}
                  mode="multiple"
                  className="rp-wide"
                  value={options.columns}
                  onChange={(v: ReportColumn[]) => opt({ columns: v })}
                  options={(Object.keys(COLUMN_LABEL) as ReportColumn[])
                    .filter((c) => audience === "private" || c !== "notes")
                    .map((c) => ({ value: c, label: COLUMN_LABEL[c] }))}
                />
              </>
            )}
            <label className="rp-lbl" htmlFor={ids.header}>Header line</label>
            <Input
              id={ids.header}
              maxLength={200}
              placeholder="For example: Privileged and confidential"
              value={options.header_line}
              onChange={(e) => opt({ header_line: e.target.value })}
            />
          </section>
        </div>

        <section className="rp-preview" aria-label="Preview, page 1">
          <h3 className="rp-n-line"><span className="rp-n">4</span> Preview, page 1</h3>
          {preview.isPending ? (
            <Skeleton active />
          ) : preview.isError ? (
            <Alert type="error" showIcon banner title={errorText(preview.error, "preview")} />
          ) : (
            // The server escapes every value and writes only fixed tags (report_render.preview_html).
            <div className="rp-paper" dangerouslySetInnerHTML={{ __html: p?.html ?? "" }} />
          )}
        </section>
      </div>
    </div>
  );
}
