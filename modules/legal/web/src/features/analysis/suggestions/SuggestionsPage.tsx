import { ExclamationCircleOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, Button, Result, Skeleton } from "antd";
import { useMemo, useState, type KeyboardEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, StatusChip } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { AiMark } from "@caseorg/core-web/features/ai/AiMark";
import { SourcePane, useSourceParams } from "@caseorg/viewers/SourcePane";
import "../analysis.css";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { copyLinkItem, useMenuKit, withMenu } from "../../claims/menuKit";
import { useSuggestionMenu } from "./suggestionMenus";
import { errorText, KIND_LABELS, listQuery, ORIGIN_OPTIONS, sgApi, sgKeys, STATUS_OPTIONS, STATUS_TONE, type StatusFilter } from "./api";
import { CitationState } from "./CitationState";
import { FindPanel } from "./FindPanel";
import { FactScanPanel } from "./FactScanPanel";
import { SearchTermsPane } from "./SearchTermsPane";
import { SuggestionPane } from "./SuggestionPane";
import type { SuggestionKind, SuggestionSummary } from "./types";
import "./suggestions.css";

type RightTab = "details" | "source" | "find" | "terms";

/**
 * AI and rule suggestions: a review queue of candidates. A suggestion is never a
 * record until someone accepts it, and accepting adds it to the private working analysis with that record's normal
 * defaults — it is not a finding and changes nobody's access.
 * Tabs: status, with counts · filter bar: kind and origin · centre: the suggestions as a keyboard-accessible table.
 * Right: Details | Source | Find (rules, Ask AI, recent runs) | Search terms.
 * URL: /c/:code/analysis/suggestions?status=&kind=&origin=&sel=SG1 (+ source=&v=&page=&anchor= for the Source tab).
 */
export function SuggestionsPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  // The app remembers a screen's last address, so a value it does not know must not stay in the way.
  const rawStatus = params.get("status");
  const status: StatusFilter = rawStatus === "all" ? "all" : STATUS_OPTIONS.find((o) => o.value === rawStatus)?.value ?? "proposed";
  const kind = Object.keys(KIND_LABELS).find((k) => k === params.get("kind"));
  const origin = ORIGIN_OPTIONS.find((o) => o.value === params.get("origin"))?.value;
  const sel = params.get("sel");
  const source = useSourceParams();
  // ?panel=find or ?panel=terms opens the panel there (AI suggestions → Find suggestions).
  const asked = (["find", "terms"] as const).find((k) => k === params.get("panel"));
  const [rightTab, setRightTab] = useState<RightTab>(asked ?? (source.label ? "source" : "details"));

  /** Counts presses of "Find suggestions", each of which opens the panel on its Find tab. */
  const [finding, setFinding] = useState(asked ? 1 : 0);
  const navigate = useNavigate();
  const kit = useMenuKit();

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

  return (
    <Workspace
      id="analysis-suggestions"
      limits={{ right: { def: 400, min: 320, max: 900 } }}
      reveal={{ right: [sel, source.label, source.anchor, finding].filter(Boolean).join("|") || undefined }}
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
          {
            key: "find",
            label: "Find",
            children: (
              <div className="sg-filters">
                <FindPanel code={code} ready={ready} />
                <FactScanPanel key={code} code={code} ready={ready} />
              </div>
            ),
          },
          { key: "terms", label: "Search terms", children: <SearchTermsPane code={code} ready={ready} /> },
        ],
        activeTab: rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
      }}
    >
      <div className="an-centre">
        <PageHeader title="Suggestions" sub={data && `${rows.length} ${rows.length === 1 ? "suggestion" : "suggestions"}`} actions={<>
          <Button type="primary" icon={<SearchOutlined />} onClick={() => {
            setRightTab("find");
            setFinding((n) => n + 1);
          }}>
            Find suggestions
          </Button>
          <MoreMenu label="More for this view" items={[
            { key: "runs", label: "Review document runs", onSelect: () => navigate(`/c/${encodeURIComponent(code)}/analysis/documents?view=runs`) },
            copyLinkItem(kit, hrefWith({}), "Copy link to this view"),
          ]} />
        </>} />
        <PageTabs>
          <ViewTabs label="Suggestions by status" active={status}
            onSelect={(key) => update({ status: key === "proposed" ? undefined : key, sel: undefined })}
            tabs={[
              ...STATUS_OPTIONS.map((s) => ({ key: s.value, label: s.label, count: data ? counts[s.value] ?? 0 : undefined, title: s.hint })),
              { key: "all", label: "All", count: data ? total : undefined },
            ]} />
        </PageTabs>
        <FilterBar label="Suggestion filters"
          fields={[
            { key: "kind", label: "Kind", section: "Kind", multiple: false,
              options: (Object.keys(KIND_LABELS) as SuggestionKind[]).map((k) => ({ value: k, label: KIND_LABELS[k] })) },
            { key: "origin", label: "Origin", section: "Origin", multiple: false, options: ORIGIN_OPTIONS },
          ]}
          value={{ kind: kind ? [kind] : [], origin: origin ? [origin] : [] }}
          onChange={(next) => update({ kind: next.kind?.[0], origin: next.origin?.[0], sel: undefined })}
          onClearAll={kind || origin ? () => update({ kind: undefined, origin: undefined, sel: undefined }) : undefined}
          trailing={data?.truncated && (
            <span className="mp-truncated" role="status">
              <ExclamationCircleOutlined aria-hidden /> Showing the first 500. Narrow by kind or origin.
            </span>
          )} />
        <div className="an-body">
          <p className="sg-quiet sg-intro">Candidates only. Nothing here is part of the analysis until you accept it, and accepting is not a finding.</p>
          {list.isPending ? (
            <div className="u5-pad"><Skeleton active /></div>
          ) : list.isError ? (
            <Alert type="error" showIcon banner title={errorText(list.error, "suggestions")} />
          ) : rows.length === 0 ? (
            <EmptyState title="No suggestions in this view">
              Use “Find suggestions” to run the rules or ask AI, or choose another tab.
            </EmptyState>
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
              <td><StatusChip tone={STATUS_TONE[r.status]}>{r.status_label}</StatusChip></td>
              <td>
                <CitationState s={r} />
              </td>
              {/* "AI" / "Rule" / "Import" here; the full origin (model, run) is in the tooltip and the review pane. */}
              <td className="sg-origin" title={r.origin_label}>
                {r.origin === "ai" ? <AiMark plain>AI</AiMark> : r.origin_label.split(":")[0]}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
