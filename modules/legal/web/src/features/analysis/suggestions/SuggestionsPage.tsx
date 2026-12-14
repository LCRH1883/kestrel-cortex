import { ExclamationCircleOutlined } from "@ant-design/icons";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, Result, Select, Skeleton } from "antd";
import { useMemo, useState, type KeyboardEvent } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { ListRow, PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { SourcePane, useSourceParams } from "@caseorg/viewers/SourcePane";
import "../analysis.css";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { withMenu } from "../../claims/menuKit";
import { useSuggestionMenu } from "./suggestionMenus";
import { errorText, KIND_LABELS, listQuery, ORIGIN_OPTIONS, sgApi, sgKeys, STATUS_OPTIONS, type StatusFilter } from "./api";
import { CitationState } from "./CitationState";
import { FindPanel } from "./FindPanel";
import { FactScanPanel } from "./FactScanPanel";
import { SearchTermsPane } from "./SearchTermsPane";
import { SuggestionPane } from "./SuggestionPane";
import type { SuggestionKind, SuggestionSummary } from "./types";
import "./suggestions.css";

type RightTab = "details" | "source" | "terms";

/**
 * AI and rule suggestions: a review queue of candidates. A suggestion is never a
 * record until someone accepts it, and accepting adds it to the private working analysis with that record's normal
 * defaults — it is not a finding and changes nobody's access.
 * Left: status (with counts), kind, origin, and "Find suggestions" (rules, Ask AI, recent runs).
 * Centre: the suggestions as a keyboard-accessible table. Right: Details | Source | Search terms.
 * URL: /c/:code/analysis/suggestions?status=&kind=&origin=&sel=SG1 (+ source=&v=&page=&anchor= for the Source tab).
 */
export function SuggestionsPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const status = (params.get("status") as StatusFilter | null) ?? "proposed";
  const kind = params.get("kind") ?? undefined;
  const origin = params.get("origin") ?? undefined;
  const sel = params.get("sel");
  const source = useSourceParams();
  const [rightTab, setRightTab] = useState<RightTab>(source.label ? "source" : "details");

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const ready = !!proceeding;
  const q = listQuery({ status, kind, origin });
  const list = useQuery({
    queryKey: sgKeys.list(code, q),
    queryFn: () => sgApi.list(code, q),
    enabled: ready,
    placeholderData: keepPreviousData,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 1,
  });

  /** The current page URL with some query values changed: a real link target for references in the table. */
  function hrefWith(changes: Record<string, string | undefined>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v === undefined) next.delete(k);
      else next.set(k, v);
    }
    return `/c/${encodeURIComponent(code ?? "")}/analysis/suggestions?${next}`;
  }

  function update(changes: Record<string, string | undefined>, replace = false) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          if (v === undefined) next.delete(k);
          else next.set(k, v);
        }
        return next;
      },
      { replace },
    );
  }

  const data = list.isError ? undefined : list.data;
  const rows = useMemo(() => data?.results ?? [], [data]);
  const counts = data?.counts ?? {};
  const total = Object.values(counts).reduce((a, b) => a + (b ?? 0), 0);

  function select(r: SuggestionSummary) {
    update({ sel: r.local_id });
    if (rightTab !== "details") setRightTab("details");
  }

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  const statusLabel = status === "all" ? "All" : STATUS_OPTIONS.find((s) => s.value === status)?.label ?? status;

  return (
    <Workspace
      id="analysis-suggestions"
      limits={{ left: { def: 300, max: 460 }, right: { def: 440, min: 320, max: 900 } }}
      reveal={{ right: [sel, source.label, source.anchor].filter(Boolean).join("|") || undefined }}
      left={{
        label: "Filters and finding suggestions",
        title: "Filters",
        content: (
          <div className="mp-filters sg-filters">
            <PanelSection title="Status" count={total}>
              {STATUS_OPTIONS.map((s) => (
                <ListRow
                  key={s.value}
                  selected={status === s.value}
                  title={s.label}
                  aria-description={s.hint}
                  trailing={<span className="num">{counts[s.value] ?? 0}</span>}
                  onClick={() => update({ status: s.value === "proposed" ? undefined : s.value, sel: undefined })}
                />
              ))}
              <ListRow
                selected={status === "all"}
                title="All"
                trailing={<span className="num">{total}</span>}
                onClick={() => update({ status: "all", sel: undefined })}
              />
            </PanelSection>
            <PanelSection title="Statement transactions">
              <div className="an-pad">
                <RefLink to={`/c/${encodeURIComponent(code)}/analysis/documents`}>Review document runs</RefLink>
              </div>
            </PanelSection>
            <PanelSection title="Kind">
              <div className="an-pad mp-field">
                <Select
                  size="small"
                  allowClear
                  placeholder="All kinds"
                  aria-label="Kind of suggestion"
                  style={{ width: "100%" }}
                  value={kind ?? null}
                  onChange={(v: string | null) => update({ kind: v ?? undefined, sel: undefined })}
                  options={(Object.keys(KIND_LABELS) as SuggestionKind[]).map((k) => ({ value: k, label: KIND_LABELS[k] }))}
                />
              </div>
            </PanelSection>
            <PanelSection title="Origin">
              <ListRow selected={!origin} title="Any origin" onClick={() => update({ origin: undefined, sel: undefined })} />
              {ORIGIN_OPTIONS.map((o) => (
                <ListRow
                  key={o.value}
                  selected={origin === o.value}
                  title={o.label}
                  onClick={() => update({ origin: origin === o.value ? undefined : o.value, sel: undefined })}
                />
              ))}
            </PanelSection>
            <FindPanel code={code} ready={ready} />
            <FactScanPanel key={code} code={code} ready={ready} />
          </div>
        ),
      }}
      right={{
        label: "Suggestion details, source and search terms",
        title: "Details",
        tabs: [
          {
            key: "details",
            label: "Details",
            children: <SuggestionPane code={code} localId={sel} onOpenSource={() => setRightTab("source")} />,
          },
          { key: "source", label: "Source", children: <SourcePane code={code} /> },
          { key: "terms", label: "Search terms", children: <SearchTermsPane code={code} ready={ready} /> },
        ],
        activeTab: rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
      }}
    >
      <div className="an-centre">
        <Toolbar>
          <span className="an-tb-title">Suggestions</span>
          {data && (
            <span className="cl-meta">
              <span className="num">{rows.length}</span> {rows.length === 1 ? "suggestion" : "suggestions"}
              {" · "}
              {statusLabel.toLowerCase()}
              {kind ? ` · ${KIND_LABELS[kind as SuggestionKind] ?? kind}` : ""}
              {origin ? ` · ${ORIGIN_OPTIONS.find((o) => o.value === origin)?.label ?? origin}` : ""}
            </span>
          )}
          {data?.truncated && (
            <span className="mp-truncated" role="status">
              <ExclamationCircleOutlined aria-hidden /> Showing the first 500. Narrow by kind or origin.
            </span>
          )}
        </Toolbar>
        <div className="an-body">
          <p className="an-note sg-intro">
            Suggestions are candidates from rules or an AI assistant. Nothing here is part of the analysis until you accept
            it, and accepting is not a finding.
          </p>
          {list.isPending ? (
            <Skeleton active style={{ padding: 16 }} />
          ) : list.isError ? (
            <Alert type="error" showIcon banner title={errorText(list.error, "suggestions")} />
          ) : rows.length === 0 ? (
            <div className="sg-empty">
              <p>No suggestions in this view.</p>
              <p className="an-note">Use “Run rules” or “Ask AI” under Find suggestions, or choose another status.</p>
            </div>
          ) : (
            <SuggestionTable
              code={code ?? ""}
              rows={rows}
              selected={sel}
              onSelect={select}
              hrefOf={(id) => hrefWith({ sel: id })}
            />
          )}
        </div>
      </div>
    </Workspace>
  );
}

function rowKeys(r: SuggestionSummary, onSelect: (r: SuggestionSummary) => void) {
  return {
    tabIndex: 0,
    onClick: () => onSelect(r),
    onKeyDown: (e: KeyboardEvent<HTMLTableRowElement>) => {
      if (e.target !== e.currentTarget) return;
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        onSelect(r);
      } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const sib = e.key === "ArrowDown" ? e.currentTarget.nextElementSibling : e.currentTarget.previousElementSibling;
        (sib as HTMLElement | null)?.focus();
      }
    },
  };
}

function SuggestionTable({
  code,
  rows,
  selected,
  onSelect,
  hrefOf,
}: {
  code: string;
  rows: SuggestionSummary[];
  selected: string | null;
  onSelect: (r: SuggestionSummary) => void;
  hrefOf: (localId: string) => string;
}) {
  const { bind, menu } = useContextMenuAt();
  const rowMenu = useSuggestionMenu(code, onSelect, hrefOf);
  return (
    <div className="mp-table sg-table">
      {menu}
      <table aria-label="Suggestions">
        <caption>Suggestions · {rows.length}. Select a row (Enter) to review it.</caption>
        {/* Fixed widths so the table always fits its pane; "Would add" takes what is left. */}
        <colgroup>
          <col style={{ width: 52 }} />
          <col />
          <col style={{ width: 88 }} />
          <col style={{ width: 140 }} />
          <col style={{ width: 56 }} />
        </colgroup>
        <thead>
          <tr>
            <th scope="col">ID</th>
            <th scope="col">Would add</th>
            <th scope="col">Status</th>
            <th scope="col">Citations</th>
            <th scope="col">Origin</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={r.local_id}
              aria-selected={selected === r.local_id}
              className={selected === r.local_id ? "mp-sel" : undefined}
              data-key={r.local_id}
              {...withMenu(rowKeys(r, onSelect), bind(() => rowMenu(r)))}
            >
              <td className="sg-id">
                <RefLink to={hrefOf(r.local_id)} title={`Open ${r.local_id}`} onClick={() => onSelect(r)}>
                  <span className="id">{r.local_id}</span>
                </RefLink>
              </td>
              <td className="sg-adds">
                {/* The kind sits on a small line above what it would add, as in the gaps table. */}
                <div className="sg-kind">{r.kind_label || KIND_LABELS[r.kind]}</div>
                {/* Clamped to three lines; the full text is in the tooltip and in the review pane. */}
                <div className="mp-cell-title sg-clamp" title={r.title}>
                  {r.title}
                </div>
              </td>
              <td className={`sg-status sg-status-${r.status}`}>{r.status_label}</td>
              <td>
                <CitationState s={r} />
              </td>
              {/* "AI" / "Rule" / "Import" here; the full origin (model, run) is in the tooltip and the review pane. */}
              <td className="sg-origin" title={r.origin_label}>
                {r.origin_label.split(":")[0]}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
