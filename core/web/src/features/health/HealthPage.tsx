import { CheckCircleFilled, ReloadOutlined, WarningFilled } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Select, Skeleton, Table } from "antd";
import { useState, type KeyboardEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { rememberedProceeding } from "@caseorg/ui/AppHeader";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import {
  api,
  type CoverageCounts,
  type CoverageSource,
  type Health,
  type Proceeding,
  type RunStatus,
} from "@caseorg/api-client/api";
import { LIST_ROW_SELECTOR, ListRow, PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { sourceMenuItems, useRetrySource } from "./healthMenus";
import "../chronology/chronology.css";
import "./health.css";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

const LABELS: Record<string, string> = {
  database: "Database",
  pgvector: "pgvector extension",
  worker: "Background worker",
  vault: "File vault",
  file_detection: "File type detection",
  agent_data: "AI agent data folder",
  ocr: "OCR (Tesseract, English + Korean)",
  ocrmypdf: "OCRmyPDF",
  ghostscript: "Ghostscript (used by OCR)",
  libreoffice: "LibreOffice (Word → PDF)",
  pandoc: "Pandoc",
  qpdf: "qpdf",
  pg_tools: "PostgreSQL backup tools",
  search_index: "Search coverage",
  ai: "AI endpoint",
};

// Coverage buckets, in processing order.
const BUCKETS: { key: keyof CoverageCounts; label: string; warn?: boolean }[] = [
  { key: "pending", label: "Waiting" },
  { key: "running", label: "Processing" },
  { key: "ready", label: "Ready (searchable)" },
  { key: "needs_review", label: "Needs review / partial", warn: true },
  { key: "failed", label: "Failed", warn: true },
  { key: "unsupported", label: "Not processed yet" },
];

/** Status as a dot (red/amber/green mean status only). */
const STATUS_DOT: Record<RunStatus, string> = {
  pending: "",
  running: "u5-dot-running",
  ready: "u5-dot-ok",
  needs_review: "u5-dot-warn",
  failed: "u5-dot-error",
  unsupported: "",
};

const srcKey = (r: CoverageSource) => `${r.label}-${r.version}`;

function jump(id: string) {
  const el = document.getElementById(id);
  if (!el) return;
  el.scrollIntoView({ block: "start" });
  el.classList.add("flash");
  window.setTimeout(() => el.classList.remove("flash"), 1200);
}

/** ↑/↓ move through a list of ListRows. */
function arrowNav(e: KeyboardEvent<HTMLElement>) {
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const rows = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>(LIST_ROW_SELECTOR));
  if (!rows.length) return;
  e.preventDefault();
  const at = rows.indexOf(document.activeElement as HTMLButtonElement);
  rows[Math.max(0, Math.min(rows.length - 1, at < 0 ? 0 : at + (e.key === "ArrowDown" ? 1 : -1)))].focus();
}

/*
 * System health: /health. Not a proceeding screen.
 * Left: Services and Coverage (jump links, proceeding picker). Centre: service status rows,
 * the coverage table and the incomplete sources. Right: the selected source, with Retry.
 */
export function HealthPage() {
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const [picked, setPicked] = useState<string | undefined>();
  const [selected, setSelected] = useState<string | undefined>();
  const remembered = rememberedProceeding();
  const code =
    picked ?? proceedings.data?.find((p) => p.code === remembered)?.code ?? proceedings.data?.[0]?.code;

  const health = useQuery({
    queryKey: ["health", code],
    queryFn: () => api<Health>(code ? `health?proceeding=${encodeURIComponent(code)}` : "health"),
    staleTime: 0,
    enabled: !proceedings.isPending,
  });
  const coverage = health.data?.coverage;
  const scoped = coverage?.proceeding;
  const checks = Object.entries(health.data?.checks ?? {});
  const failing = checks.filter(([, c]) => !c.ok).length;
  const source = scoped?.sources.find((s) => srcKey(s) === selected);
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const retry = useRetrySource(scoped?.proceeding ?? "");
  const sourceMenu = useContextMenuAt();
  const copy = (text: string, what: string) => sharedCopy(message, text, what);

  const left = (
    <>
      <PanelSection title="Services" count={checks.length || undefined}>
        <div style={{ margin: "0 -12px" }} onKeyDown={arrowNav}>
          {health.isPending && <p className="u5-hint">Checking…</p>}
          {checks.map(([key, c]) => (
            <ListRow
              key={key}
              onClick={() => jump(`hl-svc-${key}`)}
              title={
                <span className="u5-flag hl-svc-row" title={LABELS[key] ?? key}>
                  <span className={`dot ${c.ok ? "u5-dot-ok" : "u5-dot-warn"}`} aria-hidden />
                  <span className="hl-svc-row-name">{LABELS[key] ?? key}</span>
                </span>
              }
              trailing={c.ok ? undefined : <span className="muted" style={{ fontSize: 12 }}>needs attention</span>}
            />
          ))}
        </div>
      </PanelSection>
      <PanelSection title="Coverage">
        <Select
          aria-label="Proceeding for coverage gaps"
          style={{ width: "100%" }}
          value={code}
          loading={proceedings.isPending}
          onChange={(v) => {
            setPicked(v);
            setSelected(undefined);
          }}
          options={(proceedings.data ?? []).map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` }))}
        />
        <div style={{ margin: "8px -12px 0" }} onKeyDown={arrowNav}>
          <ListRow
            onClick={() => jump("hl-coverage")}
            title="Counts by state"
            trailing={<span className="num muted">{coverage ? total(coverage.totals) : ""}</span>}
          />
          <ListRow
            onClick={() => jump("hl-sources")}
            title={`Incomplete sources${scoped ? ` in ${scoped.proceeding}` : ""}`}
            trailing={<span className="num muted">{scoped?.sources.length ?? ""}</span>}
          />
        </div>
      </PanelSection>
    </>
  );

  const right = source ? (
    <SourceDetail source={source} code={scoped!.proceeding} />
  ) : (
    <p className="u5-hint">
      {selected
        ? "That source is no longer incomplete. Check again to refresh the list."
        : "Select a failed or partial source to see what happened and retry it."}
    </p>
  );

  return (
    <Workspace
      id="health"
      reveal={{ right: selected }}
      left={{ title: "Health", label: "Health sections", content: left }}
      right={{ title: source ? `Source · ${source.label}` : "Source", label: "Source", content: right }}
    >
      <Toolbar>
        <h1 className="hl-title">System health</h1>
        {health.data && (
          <span className="u5-flag muted">
            <span className={`dot ${failing ? "u5-dot-warn" : "u5-dot-ok"}`} aria-hidden />
            {failing ? `${failing} need${failing === 1 ? "s" : ""} attention` : "Everything is running"}
          </span>
        )}
        <span style={{ flex: 1 }} />
        <Button size="small" icon={<ReloadOutlined />} onClick={() => health.refetch()} loading={health.isFetching}>
          Check again
        </Button>
      </Toolbar>
      <div className="hl-scroll">
        {health.isPending && (
          <div style={{ padding: 16 }}>
            <Skeleton active />
          </div>
        )}
        {health.isError && (
          <div style={{ padding: 16 }}>
            <Alert type="error" showIcon title="Could not reach the server" description={health.error.message} />
          </div>
        )}
        {health.data && (
          <section aria-labelledby="hl-services-h" className="hl-section">
            <div className="hl-head" id="hl-services-h">
              Services <span className="num">{checks.length}</span>
            </div>
            {checks.map(([key, c]) => (
              <div key={key} id={`hl-svc-${key}`} className="hl-svc">
                {c.ok ? (
                  <CheckCircleFilled className="hl-ok" aria-label="OK" />
                ) : (
                  <WarningFilled className="hl-warn" aria-label="Needs attention" />
                )}
                <span className="hl-svc-name">{LABELS[key] ?? key}</span>
                <span className={`hl-svc-detail${c.ok ? "" : " warn"}`}>
                  {c.ok ? "" : "Needs attention: "}
                  {c.detail}
                </span>
              </div>
            ))}
          </section>
        )}

        {coverage && (
          <section id="hl-coverage" aria-labelledby="hl-coverage-h" className="hl-section">
            <div className="hl-head" id="hl-coverage-h">
              Text and OCR coverage
            </div>
            <p className="hl-note">
              Newest processing run of every stored version, counted by state. Only failed and partial sources are not
              fully searchable; exact and label search still find them.
            </p>
            <Table
              className="hl-table"
              size="small"
              pagination={false}
              scroll={{ x: "max-content" }}
              rowKey="key"
              dataSource={BUCKETS}
              columns={[
                { title: "State", dataIndex: "label", key: "label" },
                {
                  title: "All sources",
                  key: "all",
                  width: 120,
                  align: "right",
                  render: (_, b) => <Count n={coverage.totals[b.key] ?? 0} warn={b.warn} />,
                },
                ...(scoped
                  ? [
                      {
                        title: scoped.proceeding,
                        key: "scoped",
                        width: 120,
                        align: "right" as const,
                        render: (_: unknown, b: (typeof BUCKETS)[number]) => <Count n={scoped.counts[b.key] ?? 0} warn={b.warn} />,
                      },
                    ]
                  : []),
              ]}
            />
          </section>
        )}

        {health.data && (
          <section id="hl-sources" aria-labelledby="hl-sources-h" className="hl-section">
            <div className="hl-head" id="hl-sources-h">
              Incomplete sources{scoped ? ` in ${scoped.proceeding}` : ""}
              {scoped && <span className="num">{scoped.sources.length}</span>}
            </div>
            {scoped ? (
              <Table<CoverageSource>
                className="hl-table"
                size="small"
                scroll={{ x: "max-content" }}
                rowKey={srcKey}
                dataSource={scoped.sources}
                pagination={{ pageSize: 20, hideOnSinglePage: true, size: "small" }}
                locale={{
                  emptyText: `Every source in ${scoped.proceeding} is processed or still in the queue.`,
                }}
                rowClassName={(r) => `hl-selectable${srcKey(r) === selected ? " hl-selected" : ""}`}
                onRow={(r) => {
                  const menu = sourceMenu.bind(() =>
                    sourceMenuItems(scoped.proceeding, r, {
                      select: () => setSelected(srcKey(r)),
                      go: navigate,
                      retry: () => retry.mutate(r),
                      busy: retry.isPending,
                      copy,
                    }),
                  );
                  return {
                  tabIndex: 0,
                  "aria-selected": srcKey(r) === selected,
                  onClick: () => setSelected(srcKey(r)),
                  onContextMenu: menu.onContextMenu,
                  onKeyDown: (e) => {
                    menu.onKeyDown(e);
                    if (e.defaultPrevented) return;
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      setSelected(srcKey(r));
                    } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                      e.preventDefault();
                      const tr = e.currentTarget as HTMLElement;
                      const next = (e.key === "ArrowDown" ? tr.nextElementSibling : tr.previousElementSibling) as HTMLElement | null;
                      next?.focus();
                      next?.click();
                    }
                  },
                  };
                }}
                columns={[
                  {
                    title: "Source",
                    key: "source",
                    render: (_, r) => (
                      <span className="hl-ellipsis">
                        <span className="mono" style={{ fontWeight: 500 }}>
                          {r.label}
                        </span>{" "}
                        {r.title}
                      </span>
                    ),
                  },
                  { title: "Ver.", dataIndex: "version", key: "version", width: 52, className: "num", align: "right" },
                  { title: "Type", dataIndex: "kind", key: "kind", width: 80, render: (k: string) => <span className="muted">{k}</span> },
                  {
                    title: "State",
                    key: "state",
                    width: 150,
                    render: (_, r) =>
                      r.extraction ? (
                        <span className="u5-flag">
                          <span className={`dot ${STATUS_DOT[r.extraction.status] ?? ""}`} aria-hidden />
                          {r.extraction.status_label}
                        </span>
                      ) : (
                        <span className="muted">No processing</span>
                      ),
                  },
                  {
                    title: "What happened",
                    key: "what",
                    render: (_, r) => (
                      <span className="hl-ellipsis muted" title={r.extraction?.error}>
                        {r.extraction?.failed_step ? `${r.extraction.failed_step}: ` : ""}
                        {r.extraction?.error}
                      </span>
                    ),
                  },
                ]}
              />
            ) : (
              <p className="hl-note">Choose a proceeding on the left to list its incomplete sources.</p>
            )}
            {sourceMenu.menu}
          </section>
        )}
      </div>
    </Workspace>
  );
}

function total(c: CoverageCounts) {
  return BUCKETS.reduce((n, b) => n + (c[b.key] ?? 0), 0);
}

function Count({ n, warn }: { n: number; warn?: boolean }) {
  return <span className={`num${warn && n > 0 ? " hl-warn-num" : ""}`}>{n}</span>;
}

function SourceDetail({ source: r, code }: { source: CoverageSource; code: string }) {
  const run = r.extraction;
  const retry = useRetrySource(code);
  return (
    <>
      <div style={{ padding: "12px 12px 8px" }}>
        <div className="mono" style={{ fontWeight: 500 }}>
          {r.label}
        </div>
        <div style={{ fontSize: 14 }}>{r.title}</div>
      </div>
      <div className="chr-actions" style={{ padding: "0 12px 12px", gap: 8 }}>
        {run?.can_retry && (
          <Button type="primary" size="small" icon={<ReloadOutlined />} loading={retry.isPending} onClick={() => retry.mutate(r)}>
            Retry
          </Button>
        )}
        <Link to={`/c/${code}/evidence/${encodeURIComponent(r.label)}`} style={{ lineHeight: "24px" }}>
          Open in Evidence
        </Link>
      </div>
      <PanelSection title="What happened">
        <PropertyList>
          <Prop label="State">
            {run ? (
              <span className="u5-flag">
                <span className={`dot ${STATUS_DOT[run.status] ?? ""}`} aria-hidden />
                {run.status_label}
              </span>
            ) : (
              "No processing"
            )}
          </Prop>
          {run?.failed_step && <Prop label="Step">{run.failed_step}</Prop>}
          {run?.error && <Prop label="Reason">{run.error}</Prop>}
          {run && (
            <Prop label="Attempts">
              <span className="num">{run.attempts}</span>
            </Prop>
          )}
          {run?.finished_at && (
            <Prop label="Finished">
              <span className="num">{formatDateTime(run.finished_at)}</span>
            </Prop>
          )}
        </PropertyList>
      </PanelSection>
      <PanelSection title="Source">
        <PropertyList>
          <Prop label="Version">
            <span className="num">{r.version}</span>
          </Prop>
          <Prop label="File">{r.original_name || null}</Prop>
          <Prop label="Type">{r.kind}</Prop>
          {run?.page_count != null && (
            <Prop label="Pages">
              <span className="num">{run.page_count}</span>
            </Prop>
          )}
          {run && run.ocr_pages.length > 0 && (
            <Prop label="OCR pages">
              <span className="num">
                {run.ocr_pages.map((p, i) => (
                  <span key={p}>
                    {i > 0 && ", "}
                    <RefLink to={readerUrl(code, r.label, r.version, p)} title={`Open page ${p} in the reader`}>
                      {p}
                    </RefLink>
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
