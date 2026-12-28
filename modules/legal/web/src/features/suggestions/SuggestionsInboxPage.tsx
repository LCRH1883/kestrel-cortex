import { useIsMutating, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Skeleton } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { useEvidenceAccessRefresh } from "@caseorg/core-web/features/evidence/useEvidenceAccessRefresh";
import { inboxKey } from "@caseorg/core-web/features/inbox/inboxQueues";
import { AiIcon, SearchOutlined } from "@caseorg/ui/icons";
import { FilterBar, type FacetField } from "@caseorg/ui/lists/FilterBar";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { useAcceptSeveral } from "./AcceptSeveral";
import { Decide } from "./Decide";
import { SuggestionTable } from "./SuggestionTable";
import { suggestionsKey } from "./suggestionsApi";
import {
  kindCounts, parseSource, parseView, shortRun, sourceCounts, SOURCES, SOURCE_WORDS, STATUS_WORDS, VIEWS, visibleRows,
  type SuggestionsResponse, type View,
} from "./suggestionWords";
import "./suggestionsInbox.css";

export { suggestionsKey, suggestionsWaiting } from "./suggestionsApi";

/**
 * Inbox → AI suggestions: everything AI wants to add to the case, from every source, in one list with one set of
 * words (Suggested, Accepted, Rejected, Out of date). Decide in the right panel; each source's own screen stays
 * for editing first. URL: /c/:code/suggestions?show=<status>&from=<source>&kind=<kind>&run=<agent run id>&sel=<key>
 */
export function SuggestionsInboxPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const view = parseView(params.get("show"));
  const source = parseSource(params.get("from"));
  const kind = params.get("kind");
  const run = params.get("run");
  const linkClaim = params.get("link_claim");
  const selKey = params.get("sel");
  const list = useQuery({
    // The run goes to the server too, so the status counts are the run's.
    queryKey: [...suggestionsKey(code), view, run ?? "", linkClaim ?? ""],
    meta: { dependsOnEvidenceAccess: true },
    staleTime: 0,
    refetchOnMount: "always",
    queryFn: ({ signal }) => api<SuggestionsResponse>(
      `proceedings/${encodeURIComponent(code)}/inbox/suggestions?status=${view}${linkClaim ? `&link_claim=${encodeURIComponent(linkClaim)}` : ""}${run ? `&run=${encodeURIComponent(run)}` : ""}`,
      { signal, cache: "no-store" },
    ),
  });
  // A decision in any embedded panel ends a mutation: read the list and the counts again then.
  const qc = useQueryClient();
  useEvidenceAccessRefresh(useCallback(() => {
    void qc.resetQueries({ queryKey: suggestionsKey(code) });
  }, [qc, code]));
  const refresh = () => {
    // Refresh the destination before exposing an accepted link back to a cached worksheet.
    for (const key of ["brief", "matrix", "claims", "uses", "evidence-uses"]) {
      void qc.invalidateQueries({ queryKey: [key, code] });
    }
    void qc.invalidateQueries({ queryKey: suggestionsKey(code) });
  };
  const mutating = useIsMutating();
  const wasMutating = useRef(0);
  useEffect(() => {
    if (wasMutating.current > 0 && mutating === 0) void qc.invalidateQueries({ queryKey: suggestionsKey(code) });
    wasMutating.current = mutating;
  }, [mutating, qc, code]);

  const data = list.isSuccess && !list.isFetching ? list.data : undefined;
  const all = data?.results ?? [];
  // The agent run narrows everything below it; each filter's counts say what choosing it would show.
  const ofRun = useMemo(() => visibleRows(all, undefined, { run }), [all, run]);
  const ofSource = useMemo(() => visibleRows(ofRun, source), [ofRun, source]);
  const rows = useMemo(() => visibleRows(ofSource, undefined, { kind }), [ofSource, kind]);
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  const several = useAcceptSeveral({ code, rows, ticked, setTicked, onDone: refresh });
  const perSource = sourceCounts(ofRun);
  const kinds = kindCounts(ofSource, kind);
  const selected = rows.find((r) => r.key === selKey) ?? all.find((r) => r.key === selKey);

  const set = (patch: Record<string, string | undefined>) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      for (const [k, v] of Object.entries(patch)) {
        if (v) next.set(k, v);
        else next.delete(k);
      }
      return next;
    });
  const choose = (key: string | undefined, replace = false) => setParams((prev) => {
    const next = new URLSearchParams(prev);
    if (key) next.set("sel", key);
    else next.delete("sel");
    return next;
  }, { replace });

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      const typing = !!el?.closest?.("input, textarea, select, [contenteditable='true'], .ant-select, .ant-modal");
      const action = inboxKey(e, typing);
      if (action?.kind !== "move" || !rows.length) return;
      e.preventDefault();
      const i = rows.findIndex((r) => r.key === selKey);
      const next = i < 0 ? 0 : Math.min(rows.length - 1, Math.max(0, i + action.step));
      choose(rows[next].key, true);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }); // eslint-disable-line react-hooks/exhaustive-deps

  const counts = data?.counts;
  const viewCount = (v: View) =>
    !counts ? undefined : v === "all" ? Object.values(counts).reduce((a, b) => a + b, 0) : counts[v];
  const waiting = counts?.suggested;
  const base = `/c/${encodeURIComponent(code)}`;
  const fields: FacetField[] = [
    { key: "from", label: "From", section: "From", multiple: false,
      options: SOURCES.map((s) => ({ value: s, label: SOURCE_WORDS[s], count: data ? perSource[s] : undefined })) },
    { key: "kind", label: "Kind", section: "Kind", multiple: false,
      options: kinds.map((k) => ({ value: k.kind, label: k.kind, count: data ? k.count : undefined })) },
  ];
  const pills = [
    ...(linkClaim ? [{ key: "claim", text: `Evidence links for ${linkClaim}`, onRemove: () => set({ link_claim: undefined }) }] : []),
    ...(run ? [{ key: "run", text: `Agent run ${shortRun(run)}`, onRemove: () => set({ run: undefined }) }] : []),
  ];

  return (
    <Workspace
      id="inbox-suggestions"
      limits={{ right: { def: 400 } }}
      reveal={{ right: selected?.key }}
      right={{
        label: "Decide",
        title: "Decide",
        content: selected ? (
          <Decide key={selected.key} code={code} row={selected} onDone={refresh} onOpenSource={() => navigate(selected.open)} />
        ) : (
          <p className="empty-line">Select a suggestion to see it and accept or reject it.</p>
        ),
      }}
    >
      <PageHeader
        title="AI suggestions"
        sub={waiting === undefined ? undefined : waiting ? `${waiting} waiting for you` : "Nothing waiting"}
        actions={
          <MoreMenu label="Find suggestions" className="sgi-find" items={[
            { key: "facts", label: "Find links and facts…", onSelect: () => navigate(`${base}/analysis/suggestions?panel=find`) },
            { key: "agent", label: "Give an agent a task…", onSelect: () => navigate(`${base}/agents`) },
            { key: "statements", label: "Statement transactions", onSelect: () => navigate(`${base}/analysis/documents`) },
            { type: "divider" },
            { key: "terms", label: "Search terms", onSelect: () => navigate(`${base}/analysis/suggestions?panel=terms`) },
          ]}>
            <SearchOutlined aria-hidden /> Find suggestions
          </MoreMenu>
        }
      />
      <PageTabs>
        <ViewTabs label="Suggestions by status" active={view} controls="ai-suggestions"
          tabs={VIEWS.map((v) => ({ key: v, label: STATUS_WORDS[v], count: viewCount(v) }))}
          onSelect={(v) => set({ show: v === "suggested" ? undefined : v, sel: undefined })} />
      </PageTabs>
      <div className="sgi">
        <FilterBar label="Suggestion filters" fields={fields} value={{ from: source ? [source] : [], kind: kind ? [kind] : [] }}
          onChange={(next, key) => set({ [key]: next[key]?.[0] })}
          pills={pills}
          onClearAll={() => set({ from: undefined, kind: undefined, run: undefined, link_claim: undefined })}
          trailing={data && (
            <span className="num">
              {rows.length} {rows.length === 1 ? "suggestion" : "suggestions"}{data.truncated ? " (the newest only)" : ""}
            </span>
          )} />
        <div className="sgi-scroll" id="ai-suggestions">
          {several.result}
          {list.isPending || list.isFetching ? (
            <div className="sgi-wait"><Skeleton active /></div>
          ) : list.isError ? (
            <Alert type="error" showIcon title="Could not check suggestions." action={<Button size="small" onClick={() => void list.refetch()}>Try again</Button>} />
          ) : rows.length === 0 ? (
            <EmptyState icon={<AiIcon />} title={view === "suggested" ? "Nothing waiting" : "No suggestions here"}>
              {view === "suggested"
                ? "Suggestions arrive here when AI looks for claims, passages, links or case law."
                : run ? "This agent run has none with this status." : "None with this status and these filters."}
            </EmptyState>
          ) : (
            <SuggestionTable code={code} rows={rows} grouped={view === "all"} selected={selKey} onSelect={(key) => choose(key)}
              ticked={ticked} setTicked={setTicked} allTicked={several.all} />
          )}
          {data && (
            <p className="sgi-help">
              AI never changes the case by itself: what it finds waits here until you decide. J and K move through the list.
              {several.some && " A row with no tick box is decided one at a time."}
              {several.skips && " Select all leaves out the rows with a warning. You can still tick them yourself."}
            </p>
          )}
          {several.bar}
        </div>
      </div>
    </Workspace>
  );
}
