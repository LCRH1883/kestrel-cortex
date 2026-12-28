import { ReloadOutlined } from "@caseorg/ui/icons";
import { App as AntApp, Button, Select, Table } from "antd";
import { useNavigate } from "react-router-dom";
import type { CoverageSource, Health, Proceeding, RunStatus } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { copyText } from "@caseorg/ui/menus/copy";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { sourceMenuItems, useRetrySource } from "./healthMenus";
import { BUCKETS } from "./healthWords";
import { rowKeys } from "./rowKeys";

type Coverage = NonNullable<Health["coverage"]>;

const TONE: Record<RunStatus, "ok" | "warn" | "bad" | "info" | "neutral"> = {
  pending: "neutral",
  running: "info",
  ready: "ok",
  needs_review: "warn",
  failed: "bad",
  unsupported: "neutral",
};

export const sourceKey = (r: CoverageSource) => `${r.label}-${r.version}`;

function RunState({ run }: { run: CoverageSource["extraction"] }) {
  return run ? <StatusChip tone={TONE[run.status]}>{run.status_label}</StatusChip> : <span className="hl-quiet">No processing</span>;
}

/** Tab "Files not fully read": counts by state, then the files of one case that need a look. */
export function SourcesView({ coverage, cases, casesLoading, code, onCase, selected, onSelect }: {
  coverage: Coverage;
  cases: Proceeding[];
  casesLoading: boolean;
  code?: string;
  onCase: (code: string) => void;
  selected?: string;
  onSelect: (key: string) => void;
}) {
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const scoped = coverage.proceeding;
  const retry = useRetrySource(scoped?.proceeding ?? "");
  const menu = useContextMenuAt();
  return (
    <>
      <div className="hl-bar">
        <label htmlFor="hl-case">Case</label>
        <Select
          id="hl-case"
          aria-label="Case for files not fully read"
          value={code}
          loading={casesLoading}
          onChange={onCase}
          options={cases.map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` }))}
        />
      </div>
      <dl className="hl-counts" aria-label="Files by state">
        {BUCKETS.map((b) => (
          <div key={b.key} className={b.warn && (scoped?.counts[b.key] ?? 0) > 0 ? "is-warn" : undefined}>
            <dt>{b.label}</dt>
            <dd className="num">
              {scoped ? scoped.counts[b.key] ?? 0 : "—"}
              <span title="In all cases"> of {coverage.totals[b.key] ?? 0} in all</span>
            </dd>
          </div>
        ))}
      </dl>
      <p className="hl-note">
        The newest reading of every stored version. Files listed here are not fully searchable; exact and label search still
        find them.
      </p>
      {scoped ? (
        <Table<CoverageSource>
          className="hl-sources"
          size="small"
          tableLayout="fixed"
          rowKey={sourceKey}
          dataSource={scoped.sources}
          pagination={{ pageSize: 20, hideOnSinglePage: true, size: "small" }}
          locale={{ emptyText: `Every file in ${scoped.proceeding} has been read or is still waiting its turn.` }}
          rowClassName="hl-row"
          onRow={(r) => {
            const bound = menu.bind(() =>
              sourceMenuItems(scoped.proceeding, r, {
                select: () => onSelect(sourceKey(r)),
                go: navigate,
                retry: () => retry.mutate(r),
                busy: retry.isPending,
                copy: (text, what) => copyText(message, text, what),
              }),
            );
            return {
              tabIndex: 0,
              "aria-selected": sourceKey(r) === selected,
              onClick: () => onSelect(sourceKey(r)),
              onContextMenu: bound.onContextMenu,
              onKeyDown: (e) => {
                bound.onKeyDown(e);
                rowKeys(e, () => onSelect(sourceKey(r)));
              },
            };
          }}
          columns={[
            {
              title: "File",
              key: "source",
              width: "34%",
              ellipsis: true,
              render: (_, r) => <><RefLink to={readerUrl(scoped?.proceeding ?? "", r.label, r.version)} title="Open in the reader">{r.label}</RefLink> {r.title}</>,
            },
            { title: "Version", dataIndex: "version", key: "version", width: 80, className: "num" },
            { title: "Type", dataIndex: "kind", key: "kind", width: 80 },
            { title: "State", key: "state", width: 150, render: (_, r) => <RunState run={r.extraction} /> },
            {
              title: "What happened",
              key: "what",
              ellipsis: true,
              render: (_, r) => (
                <span title={r.extraction?.error}>
                  {r.extraction?.failed_step ? `${r.extraction.failed_step}: ` : ""}
                  {r.extraction?.error}
                </span>
              ),
            },
          ]}
        />
      ) : (
        <p className="hl-note">Choose a case to list its files.</p>
      )}
      {menu.menu}
    </>
  );
}

/** The selected file: what happened, and Retry. */
export function SourceDetail({ source: r, code }: { source: CoverageSource; code: string }) {
  const run = r.extraction;
  const retry = useRetrySource(code);
  return (
    <>
      <div className="hl-detail-head">
        <RefLink to={`/c/${code}/evidence/${encodeURIComponent(r.label)}`} title="Open in Evidence">{r.label}</RefLink>
        <h2>{r.title}</h2>
        <RunState run={run} />
        {run?.can_retry && (
          <Button type="primary" icon={<ReloadOutlined />} loading={retry.isPending} onClick={() => retry.mutate(r)}>
            Retry
          </Button>
        )}
      </div>
      <PanelSection title="What happened">
        <PropertyList>
          {run?.failed_step && <Prop label="Step">{run.failed_step}</Prop>}
          {run?.error && <Prop label="Reason">{run.error}</Prop>}
          {run && <Prop label="Attempts"><span className="num">{run.attempts}</span></Prop>}
          {run?.finished_at && <Prop label="Finished"><span className="num">{formatDateTime(run.finished_at)}</span></Prop>}
        </PropertyList>
      </PanelSection>
      <PanelSection title="File">
        <PropertyList>
          <Prop label="Version"><span className="num">{r.version}</span></Prop>
          <Prop label="File name">{r.original_name || null}</Prop>
          <Prop label="Type">{r.kind}</Prop>
          {run?.page_count != null && <Prop label="Pages"><span className="num">{run.page_count}</span></Prop>}
          {run && run.ocr_pages.length > 0 && (
            <Prop label="OCR pages">
              <span className="num">
                {run.ocr_pages.map((p, i) => (
                  <span key={p}>
                    {i > 0 && ", "}
                    <RefLink to={readerUrl(code, r.label, r.version, p)} title={`Open page ${p} in the reader`}>{p}</RefLink>
                  </span>
                ))}
              </span>
            </Prop>
          )}
          {run && <Prop label="Reading copy">{run.has_reading_copy ? "Yes" : "No"}</Prop>}
        </PropertyList>
      </PanelSection>
    </>
  );
}
