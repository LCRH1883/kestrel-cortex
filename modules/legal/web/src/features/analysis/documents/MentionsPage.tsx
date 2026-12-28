import { LeftOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Grid, Spin } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { FilterBar, type FacetField } from "@caseorg/ui/lists/FilterBar";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { FoundHeader } from "./FoundHeader";
import { IdentifierPreview } from "./IdentifierPreview";
import { MentionReview } from "./MentionReview";
import { MentionSources } from "./MentionSources";
import { MentionTable } from "./MentionTable";
import { mentionsApi } from "./mentionsApi";
import { RecentRuns } from "./RecentRuns";
import { SourceState } from "./StatementSources";
import {
  bulkPartyForGroup, groupLabel, isActiveJob, isBulkEligible, mentionUrlParams, pendingTotal,
  STATUS_FILTER_OPTIONS, type MentionStatusFilter,
} from "./mentionsModel";

/** Names and dates: the matches of one scan, reviewed one at a time at the right; without a scan, the scans to open. */
export function MentionsPage() {
  const { code = "" } = useParams();
  const [params, update] = useSearchParams();
  const qc = useQueryClient();
  const narrow = Grid.useBreakpoint().md === false;

  const id = params.get("job") ?? "";
  const group = params.get("group") ?? "";
  const rawStatus = params.get("status") ?? "pending";
  const status: MentionStatusFilter = STATUS_FILTER_OPTIONS.some((o) => o.value === rawStatus)
    ? (rawStatus as MentionStatusFilter)
    : "pending";
  const source = params.get("source") ?? "";
  const cursor = params.get("cursor") ?? "0";
  const rowParam = params.get("row") ?? "";
  const view = params.toString();
  const currentView = useRef<string | null>(null);
  useEffect(() => {
    currentView.current = view;
    return () => { currentView.current = null; };
  }, [view]);

  const [picked, setPicked] = useState<number[]>([]);
  const [nextNotice, setNextNotice] = useState<string>();
  const [tab, setTab] = useState("review");
  const [identifiersOpen, setIdentifiersOpen] = useState(false);

  const job = useQuery({
    queryKey: ["documentJob", code, id],
    queryFn: () => mentionsApi.job(code, id),
    enabled: !!id,
    retry: false,
    refetchInterval: (q) =>
      q.state.status !== "error" && isActiveJob(q.state.data)
        ? Math.min(12000, 2000 + 500 * q.state.dataUpdateCount)
        : false,
  });

  const current = job.isSuccess ? job.data : undefined;
  const isMentionsJob = !current || current.sources.every((s) => s.operation === "mentions");

  // If a statement job is opened under ?view=names, switch cleanly to the statements view.
  useEffect(() => {
    if (current && current.sources.length > 0 && current.sources.every((s) => s.operation !== "mentions")) {
      update({ job: id }, { replace: true });
    }
  }, [current, id, update]);

  const groupsQuery = useQuery({
    queryKey: ["mentionGroups", code, id],
    queryFn: () => mentionsApi.groups(code, id),
    enabled: !!current && isMentionsJob,
    retry: false,
    refetchInterval: (q) =>
      isActiveJob(current) ? Math.min(15000, 3000 + 750 * q.state.dataUpdateCount) : false,
  });

  const rowsQuery = useQuery({
    queryKey: ["mentionRows", code, id, group, status, source, cursor],
    queryFn: () => mentionsApi.page(code, id, { group: group || undefined, status, source: source || undefined, cursor }),
    enabled: !!current && isMentionsJob,
    retry: false,
    refetchInterval: (q) =>
      isActiveJob(current) ? Math.min(15000, 3000 + 750 * q.state.dataUpdateCount) : false,
  });

  const previousState = useRef(current?.state);
  useEffect(() => {
    if (previousState.current && current?.state && previousState.current !== current.state) {
      void qc.invalidateQueries({ queryKey: ["mentionGroups", code, id] });
      void qc.invalidateQueries({ queryKey: ["mentionRows", code, id] });
    }
    previousState.current = current?.state;
  }, [qc, code, id, current?.state]);

  const refresh = () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: ["documentJob", code, id] }),
      qc.invalidateQueries({ queryKey: ["mentionGroups", code, id] }),
      qc.invalidateQueries({ queryKey: ["mentionRows", code, id] }),
    ]);

  const control = useMutation({
    mutationFn: (action: "cancel" | "retry") => mentionsApi.control(code, id, action),
    onSuccess: refresh,
  });

  const groups = groupsQuery.isSuccess ? groupsQuery.data.groups : [];
  const page = current && rowsQuery.isSuccess ? rowsQuery.data : undefined;
  const rows = page?.rows ?? [];
  const sources = current?.sources ?? [];
  const activeGroup = groups.find((g) => g.key === group);
  const bulkParty = bulkPartyForGroup(activeGroup, rows);

  const staleIds = useMemo(() => new Set(sources.filter((s) => s.stale).map((s) => s.id)), [sources]);

  const eligibleIds = useMemo(
    () => (bulkParty ? rows.filter((r) => !staleIds.has(r.source.item) && isBulkEligible(r, bulkParty.id)).map((r) => r.id) : []),
    [bulkParty, rows, staleIds],
  );
  const validPicked = useMemo(
    () => picked.filter((pid) => eligibleIds.includes(pid)),
    [picked, eligibleIds],
  );

  const selected = rows.find((r) => String(r.id) === rowParam) ?? (narrow ? undefined : rows[0]);

  const setView = (
    patch: Partial<{ job: string; group: string; status: string; source: string; cursor: string; row: string }>,
    replace = false,
  ) => {
    setNextNotice(undefined);
    update(
      mentionUrlParams({
        job: patch.job !== undefined ? patch.job : id,
        group: patch.group !== undefined ? patch.group : group,
        status: patch.status !== undefined ? patch.status : status,
        source: patch.source !== undefined ? patch.source : source,
        cursor: patch.cursor !== undefined ? patch.cursor : cursor,
        row: patch.row !== undefined ? patch.row : rowParam,
      }),
      { replace },
    );
  };

  const bulk = useMutation({
    mutationFn: (action: "link" | "none_of_them") => {
      if (!bulkParty) throw new Error("Choose a single-person group for bulk review.");
      return mentionsApi.bulk(code, id, { ids: validPicked, action, party: bulkParty.id });
    },
    onSuccess: async () => {
      setPicked([]);
      await refresh();
    },
  });

  const findNext = useMutation({
    mutationFn: async ({ after, group, source }: { after: number; group: string; source: string; view: string }) => {
      const found = await mentionsApi.next(code, id, { after, group, source });
      if (found || (!after && !group)) return found;
      return mentionsApi.next(code, id, { source });
    },
    onSuccess: (found, { view }) => {
      if (view !== currentView.current) return;
      if (!found) {
        setNextNotice(source ? "No remaining names or dates to review in this document." :
          "No remaining names or dates to review in this scan.");
        return;
      }
      const alreadyShown = found.group === group && status === "pending" && rows.some((r) => r.id === found.mention.id);
      setView({
        group: found.group,
        status: "pending",
        cursor: alreadyShown ? cursor : String(Math.max(0, found.mention.id - 1)),
        row: String(found.mention.id),
      });
    },
  });

  const error = job.error || groupsQuery.error || rowsQuery.error || control.error || bulk.error || findNext.error;
  const remaining = pendingTotal(groups);
  const selectedSource = selected ? sources.find((s) => s.id === selected.source.item) : undefined;

  const review = selected && (
    <MentionReview
      key={`${id}:${selected.id}:${selected.status}:${selected.decision?.id ?? 0}:${selected.open?.id ?? 0}`}
      code={code}
      jobId={id}
      row={selected}
      stale={!!selectedSource?.stale}
      namesChanged={!!selectedSource?.names_changed}
      onRefresh={refresh}
      onDecided={() => {
        if (status === "pending") setView({ row: "" }, true);
      }}
    />
  );

  const reviewOnly = narrow && !!review && !identifiersOpen;

  const documents = <MentionSources code={code} sources={sources} />;
  const back = (label: string, onClick: () => void) =>
    <Button size="small" type="text" icon={<LeftOutlined aria-hidden />} onClick={onClick}>{label}</Button>;
  const setGroup = (key: string) => {
    setPicked([]);
    const kind = groups.find((g) => g.key === key)?.kind;
    setView({
      group: key,
      status: kind === "unread" ? "unread" : key && status === "unread" ? "pending" : status,
      cursor: "0",
      row: "",
    });
  };
  const fields: FacetField[] = [
    { key: "group", label: "Group", multiple: false,
      options: groups.map((g) => ({ value: g.key, label: groupLabel(g), count: status === "pending" ? g.pending : g.total })) },
    ...(sources.length > 1 ? [{ key: "source", label: "Document", multiple: false,
      options: sources.map((s) => ({ value: String(s.id), label: `${s.label} · v${s.version}` })) }] : []),
  ];

  if (!id) return <RecentRuns code={code} scansOnly />;

  return (
    <Workspace
      id="analysis-mentions"
      limits={{ right: { def: 375, min: 300 } }}
      reveal={{ right: selected?.id }}
      right={!narrow && !identifiersOpen && sources.length ? { label: "Match and documents",
        activeTab: review ? tab : "documents", onTabChange: setTab, tabs: [
          ...(review ? [{ key: "review", label: "Match", name: "Review match", children: review }] : []),
          { key: "documents", label: "Documents", name: "Documents in this scan", children: documents },
        ] } : undefined}
    >
      <FoundHeader code={code} tab="names" back={{ label: "All scans", onClick: () => update({ view: "names" }) }}
        actions={!reviewOnly && !identifiersOpen && <Button
          disabled={!current || isActiveJob(current) || findNext.isPending}
          loading={findNext.isPending}
          onClick={() => findNext.mutate({ after: selected?.id ?? 0, group, source, view })}
        >
          Next to review
        </Button>}
        more={identifiersOpen ? [] : [{ key: "identifiers", label: "Preview other candidates", icon: <SearchOutlined />,
          onSelect: () => setIdentifiersOpen(true) }]} />
      {reviewOnly ? <div className="di-back">{back("Back to list", () => setView({ row: "" }))}</div>
        : identifiersOpen ? <div className="di-back">{back("Back to names and dates", () => setIdentifiersOpen(false))}</div> : (
          <FilterBar label="Name and date filters" fields={fields}
            value={{ group: activeGroup ? [group] : [], source: source ? [source] : [] }}
            onChange={(next, key) => key === "group" ? setGroup(next.group?.[0] ?? "")
              : setView({ source: next.source?.[0] ?? "", cursor: "0", row: "" })}
            onClearAll={() => { setPicked([]); setView({ group: "", source: "", cursor: "0", row: "" }); }}
            trailing={<>
              {current && <span role="status"><SourceState state={current.state} /></span>}
              {groupsQuery.isSuccess && <span className="muted num">{remaining} to review{source ? " in scan" : ""}</span>}
              {isActiveJob(current) && (
                <Button size="small" disabled={control.isPending} onClick={() => control.mutate("cancel")}>Cancel</Button>
              )}
              {sources.some((s) => s.can_retry ?? s.state === "failed") && (
                <Button size="small" disabled={control.isPending} onClick={() => control.mutate("retry")}>Retry</Button>
              )}
              <PickMenu label="Review status" hideLabel value={status} options={STATUS_FILTER_OPTIONS}
                onChange={(nextStatus: MentionStatusFilter) => {
                  setPicked([]);
                  setView({ status: nextStatus, cursor: "0", row: "" });
                }} />
            </>} />
        )}

      <div className="an-body" id="found-content">
        <p className="di-hint" title="“Preview other candidates” lists matches from stored email headers separately.">
          Finds only names already approved in this case, not unknown people or who sent or received an email.
        </p>
        {error && (
          <Alert
            type="error"
            title={error.message}
            action={
              <Button size="small" onClick={() => {
                control.reset();
                bulk.reset();
                findNext.reset();
                if (id) void refresh();
              }}>
                Refresh
              </Button>
            }
          />
        )}
        {nextNotice && <Alert type="info" title={nextNotice} />}
        {group && groupsQuery.isSuccess && !activeGroup && (
          <Alert
            type="info"
            title="This group no longer has any matches under the current name rules."
            action={
              <Button size="small" onClick={() => { setPicked([]); setView({ group: "", cursor: "0", row: "" }); }}>
                Show all groups
              </Button>
            }
          />
        )}

        {identifiersOpen ? (
          <IdentifierPreview key={id} code={code} jobId={id} sources={sources} />
        ) : reviewOnly ? (
          review
        ) : (
          <>
            {(job.isLoading || rowsQuery.isLoading) && <Spin />}

            {!!rows.length && <MentionTable code={code} rows={rows} selected={selected?.id} eligible={eligibleIds} picked={validPicked}
              narrow={narrow} onOpen={(row, replace) => { setTab("review"); setView({ row: String(row) }, replace); }}
              onPick={(row, on) => setPicked((prev) => (on ? [...prev, row] : prev.filter((x) => x !== row)))} />}

            {!rows.length && !error && page && (
              <EmptyState
                title={
                  isActiveJob(current)
                    ? "Scanning documents for approved case names and dates…"
                    : status !== "all" || group || cursor !== "0"
                      ? "No matching rows for this filter"
                      : "No approved case names or dates were found in the selected documents"
                }
              />
            )}

            <div className="di-pages">
                {cursor !== "0" && (
                  <Button size="small" onClick={() => { setPicked([]); setView({ cursor: "0", row: "" }); }}>
                    First page
                  </Button>
                )}
                {page?.next && (
                  <Button size="small" onClick={() => { setPicked([]); setView({ cursor: String(page.next), row: "" }); }}>
                    Next rows
                  </Button>
                )}
            </div>
            {bulkParty && eligibleIds.length > 0 && (
              <div className="bulk-bar" role="region" aria-label="Bulk review for single person">
                <Checkbox
                  checked={validPicked.length > 0 && validPicked.length === eligibleIds.length}
                  indeterminate={validPicked.length > 0 && validPicked.length < eligibleIds.length}
                  onChange={(e) => setPicked(e.target.checked ? eligibleIds : [])}
                >
                  Select {eligibleIds.length} shown for {bulkParty.name}
                </Checkbox>
                {validPicked.length > 0 && <>
                  <Button size="small" type="primary" loading={bulk.isPending} onClick={() => bulk.mutate("link")}>
                    This is {bulkParty.name} ({validPicked.length})
                  </Button>
                  <Button size="small" loading={bulk.isPending} onClick={() => bulk.mutate("none_of_them")}
                    title="Marks selected rows as none of these people without ruling out the name for future scans">
                    None of these ({validPicked.length})
                  </Button>
                </>}
              </div>
            )}
            {narrow && documents}
          </>
        )}
      </div>
    </Workspace>
  );
}
