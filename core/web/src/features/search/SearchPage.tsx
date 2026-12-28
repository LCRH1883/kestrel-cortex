import { ExportOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Pagination, Skeleton } from "antd";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { copyText } from "@caseorg/ui/menus/copy";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { runSearch, type SearchMode, type SearchResult } from "./searchApi";
import { SearchBar, type SearchChange } from "./SearchBar";
import { SearchFilterHelp } from "./SearchFilterHelp";
import { SearchHit } from "./SearchHit";
import { SearchNotices } from "./SearchNotices";
import { SearchOperatorHelp } from "./SearchOperatorHelp";
import { SearchPreview } from "./SearchPreview";
import { chosenPlace, kindRows, placedCounts, resultGroups } from "./searchKinds";
import { MODES, kindLabel, openLabel } from "./searchWords";
import { OPEN_NEW } from "../settings/newWindow";
import "./search.css";

/**
 * Search: the words, the type and the options in one row; results under a heading per place in the app; the chosen
 * result's preview on the right. The address holds everything: q, mode, kinds, notes and page.
 */
export function SearchPage() {
  const { code = "" } = useParams();
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const asked = q.trim() !== "";
  const mode = (MODES.some((m) => m.key === params.get("mode")) ? params.get("mode") : "auto") as SearchMode;
  const meaningMode = mode === "semantic" || mode === "hybrid";
  const optionalMode = meaningMode || mode === "fuzzy";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const includeNotes = params.get("notes") !== "0";
  const kindsParam = params.get("kinds") ?? "";
  const kinds = useMemo(() => kindsParam.split(",").filter(Boolean), [kindsParam]);

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const search = useQuery({
    queryKey: ["search", code, q, mode, page, includeNotes, kindsParam],
    queryFn: () => runSearch(code, q, mode, page, includeNotes, kinds),
    enabled: !!proceeding && asked,
    placeholderData: optionalMode ? undefined : keepPreviousData,
    staleTime: 0,
  });
  // Per-type counts for the Type menu: with a type chosen, ask once more without it (same key as the unfiltered first
  // page, so it is usually cached already).
  const unfiltered = useQuery({
    queryKey: ["search", code, q, mode, 1, includeNotes, ""],
    queryFn: () => runSearch(code, q, mode, 1, includeNotes),
    enabled: !!proceeding && asked && kinds.length > 0 && !optionalMode,
    placeholderData: keepPreviousData,
  });
  const loading = search.isPending || (optionalMode && search.isFetching);
  const everything = asked && !loading ? (kinds.length && !optionalMode ? unfiltered.data : search.data) : undefined;
  const counts = placedCounts(everything?.counts ?? {}, everything?.place_counts);
  const rows = kindRows(counts, kinds, kindLabel, mode === "fuzzy" || !!counts.person);
  const tools = useListTools(loading ? [] : search.data?.results ?? [], {
    Title: r => r.title, Label: r => r.label, Type: r => kindLabel(r.kind), Excerpt: r => r.excerpt,
  }, "results on this page");
  const groups = resultGroups(tools.rows, !!tools.sort, kindLabel);
  const results = groups.flatMap((g) => g.rows);

  const [activeKey, setActiveKey] = useState<string>();
  const active = Math.max(0, results.findIndex(row => row.key === activeKey));
  const selected = results[active];
  const [reveal, setReveal] = useState(0);
  const listRef = useRef<HTMLDivElement>(null);
  useEffect(() => setActiveKey(undefined), [code, q, mode, page, includeNotes, kindsParam]);

  const { bind, menu } = useContextMenuAt();
  /** A result's context menu: open (as the preview's button), open in a new tab, copy link. */
  const hitMenu = (r: SearchResult): ContextMenuItem[] => [
    { key: "open", label: openLabel(r), icon: <ExportOutlined />, onSelect: () => navigate(r.url) },
    { key: "tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => window.open(r.url, "_blank", "noopener") },
    { type: "divider" },
    { key: "link", label: "Copy link", onSelect: () => copyText(message, window.location.origin + r.url, "Link") },
  ];

  function update(next: SearchChange) {
    const p = new URLSearchParams(params);
    if (next.q !== undefined) p.set("q", next.q);
    if (next.mode !== undefined) p.set("mode", next.mode);
    if (next.notes !== undefined) {
      if (next.notes) p.delete("notes");
      else p.set("notes", "0");
    }
    if (next.kinds !== undefined) {
      if (next.kinds.length) p.set("kinds", next.kinds.join(","));
      else p.delete("kinds");
    }
    if (next.page !== undefined && next.page > 1) p.set("page", String(next.page));
    else p.delete("page");
    setParams(p);
  }

  function onListKey(e: KeyboardEvent) {
    const delta = e.key === "ArrowDown" ? 1 : e.key === "ArrowUp" ? -1 : 0;
    if (!delta || !results.length) return;
    e.preventDefault();
    const next = Math.min(results.length - 1, Math.max(0, active + delta));
    setActiveKey(results[next].key);
    listRef.current?.querySelector<HTMLElement>(`[data-hit="${next}"]`)?.focus();
  }

  if (proceedings.isSuccess && !proceeding) {
    return (
      <>
        <PageHeader title="Search" />
        <EmptyState icon={<SearchOutlined />} title="Case not found" actions={<Button type="primary" onClick={() => navigate("/")}>Open your cases</Button>}>
          There is no case with the code {code}.
        </EmptyState>
      </>
    );
  }

  const data = search.data;
  const total = data && !loading && asked ? `${data.total}${data.capped ? "+" : ""}` : undefined;
  const place = chosenPlace(kinds, rows);
  let index = -1;

  return (
    <>
      <PageHeader
        title={asked ? <>Results for “{q.trim()}”</> : "Search"}
        name={asked ? `Results for “${q.trim()}”` : undefined}
        sub={total !== undefined ? `${total} in this case` : undefined}
        actions={asked ? tools.trigger(true) : undefined}
      />
      <Workspace
        id="search"
        reveal={{ right: reveal || undefined }}
        right={{
          label: "Preview",
          title: "Preview",
          content: selected ? <SearchPreview key={selected.key} code={code} r={selected} /> : <p className="srch-note srch-pad">Select a result to preview it.</p>,
        }}
      >
        <SearchBar
          q={q}
          mode={mode}
          notes={includeNotes}
          kinds={kinds}
          rows={rows}
          total={everything && `${everything.total}${everything.capped ? "+" : ""}`}
          onChange={update}
        />
        <div className="srch-scroll" ref={listRef} onKeyDown={onListKey}>
          {menu}
          {!asked ? (
            <div className="srch-start">
              <p>Type above, or press ⌘K anywhere. Only this case is searched.</p>
              <h2>Combining words</h2>
              <SearchOperatorHelp />
              <h2>Filters you can type</h2>
              <SearchFilterHelp />
            </div>
          ) : loading && !search.isError ? (
            <div className="srch-pad"><Skeleton active /></div>
          ) : !data || search.isError ? (
            <div className="srch-pad">
              <Alert
                type="error"
                showIcon
                title="Search failed"
                description={search.error?.message}
                action={<Button size="small" onClick={() => void search.refetch()}>Try again</Button>}
              />
            </div>
          ) : (
            <>
              <SearchNotices data={data} code={code} />
              {meaningMode && (
                <p className="srch-pad">
                  <Button type="link" size="small" className="srch-inline" onClick={() => update({ mode: "auto", page: 1 })}>Use Smart search</Button>
                </p>
              )}
              {data.results.length > 0 && !results.length && (
                <p className="srch-pad" role="status">
                  No matching rows on this page.{" "}
                  <Button type="link" size="small" className="srch-inline" onClick={tools.clearFilters}>Clear filters</Button>
                </p>
              )}
              {data.total === 0 ? (
                <EmptyState
                  icon={<SearchOutlined />}
                  title={`Nothing found for “${q.trim()}”`}
                  actions={
                    <>
                      {kinds.length > 0 && <Button onClick={() => update({ kinds: [], page: 1 })}>Search every type</Button>}
                      {(mode === "literal" || mode === "exact") && (
                        <>
                          <Button onClick={() => update({ mode: "auto", page: 1 })}>Try Smart</Button>
                          <Button onClick={() => update({ mode: "text", page: 1 })}>Try Keywords</Button>
                        </>
                      )}
                    </>
                  }
                >
                  {kinds.length ? "Only the chosen type was searched." : "Check the spelling, or use fewer words."}
                </EmptyState>
              ) : (
                <>
                  {groups.map(({ place: at, rows: hits }) => {
                    const all = at ? Math.max(hits.length, at.kinds.reduce((n, k) => n + (counts[k] ?? 0), 0)) : hits.length;
                    return (
                      <section key={at?.key ?? "sorted"} aria-label={at?.label ?? "Sorted results"}>
                        {at && (
                          <div className="srch-group">
                            <h2>{at.label}</h2>
                            <span className="srch-group-count">{all}</span>
                            {place !== at.key && (
                              <Button type="link" size="small" aria-label={`Show all ${all} in ${at.label}`} onClick={() => update({ kinds: at.kinds, page: 1 })}>
                                Show all {all}
                              </Button>
                            )}
                          </div>
                        )}
                        {hits.map((r) => {
                          index += 1;
                          return (
                            <SearchHit
                              key={r.key}
                              code={code}
                              r={r}
                              index={index}
                              active={index === active}
                              onSelect={() => {
                                setActiveKey(r.key);
                                setReveal((n) => n + 1);
                              }}
                              onFocus={() => setActiveKey(r.key)}
                              onOpen={() => navigate(r.url)}
                              menu={bind(() => hitMenu(r))}
                            />
                          );
                        })}
                      </section>
                    );
                  })}
                  {data.total > data.limit && (
                    <Pagination
                      className="srch-pager"
                      size="small"
                      current={page}
                      pageSize={data.limit}
                      total={data.total}
                      showSizeChanger={false}
                      onChange={(p) => update({ page: p })}
                    />
                  )}
                </>
              )}
            </>
          )}
        </div>
      </Workspace>
    </>
  );
}
