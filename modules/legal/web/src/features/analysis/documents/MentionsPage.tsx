import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Empty, Grid, Select, Space, Spin } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { ListRow, PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { DocumentHistory } from "./DocumentHistory";
import { MentionReview, mentionSourceUrl } from "./MentionReview";
import { IdentifierPreview } from "./IdentifierPreview";
import { mentionsApi } from "./mentionsApi";
import {
  bulkPartyForGroup,
  groupLabel,
  groupSecondary,
  isActiveJob,
  isBulkEligible,
  mentionLocation,
  mentionUrlParams,
  pendingTotal,
  segmentLabel,
  STATUS_FILTER_OPTIONS,
  statusLabel,
  type MentionRowData,
  type MentionStatusFilter,
} from "./mentionsModel";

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

  const openJob = (jobId: string) => {
    setPicked([]);
    setNextNotice(undefined);
    setIdentifiersOpen(false);
    update(mentionUrlParams({ job: jobId }));
  };

  const left = (
    <>
      <div className="an-pad di-nav-links">
        <RefLink to={`/c/${encodeURIComponent(code)}/analysis/documents`}>Statements</RefLink>
        <RefLink to={`/c/${encodeURIComponent(code)}/analysis/documents?view=accepted`}>Accepted transactions</RefLink>
      </div>
      <DocumentHistory code={code} operation="mentions" selected={id} onOpen={openJob} />
      {!!groups.length && (
        <PanelSection title="Groups" count={groups.length}>
          <ListRow
            title="All groups"
            secondary={`${remaining} to review`}
            selected={!group}
            onClick={() => {
              setPicked([]);
              setView({ group: "", cursor: "0", row: "" });
            }}
          />
          {groups.map((g) => (
            <ListRow
              key={g.key}
              title={groupLabel(g)}
              secondary={groupSecondary(g)}
              selected={group === g.key}
              onClick={() => {
                setPicked([]);
                setView({
                  group: g.key,
                  status: g.kind === "unread" ? "unread" : status === "unread" ? "pending" : status,
                  cursor: "0",
                  row: "",
                });
              }}
            />
          ))}
        </PanelSection>
      )}
      {!!sources.length && (
        <PanelSection title="Selected documents" count={sources.length}>
          {sources.length > 1 && (
            <ListRow
              title="All documents"
              selected={!source}
              onClick={() => setView({ source: "", cursor: "0", row: "" })}
            />
          )}
          {sources.map((s) => (
            <div key={s.id} className="di-source-card">
              {sources.length > 1 && (
                <ListRow
                  title={`${s.label} · v${s.version}`}
                  selected={String(s.id) === source}
                  onClick={() => setView({ source: String(s.id), cursor: "0", row: "" })}
                />
              )}
              <RefLink to={readerUrl(code, s.label, s.version)}>
                {sources.length > 1 ? "Open source" : `${s.label} · v${s.version}`}
              </RefLink>
              <div>{s.state} · {s.processed} {s.kind === "pdf" ? "page" : "block"}{s.processed === 1 ? "" : "s"}</div>
              {s.review && (
                <div>
                  {s.review.names ?? 0} {(s.review.names ?? 0) === 1 ? "name" : "names"} · {s.review.dates ?? 0}{" "}
                  {(s.review.dates ?? 0) === 1 ? "date" : "dates"}
                  {(s.review.unread ?? 0) > 0 && ` · ${s.review.unread} not read`}
                </div>
              )}
              {s.names_changed && <div>Case names changed since scan</div>}
              {s.stale && <div>Newer reading available</div>}
              {s.reason && <div>{s.reason}</div>}
              {s.flags.map((f) => <strong key={f.label}>{f.label} </strong>)}
            </div>
          ))}
        </PanelSection>
      )}
    </>
  );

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

  const rowTitle = (r: MentionRowData) => {
    if (r.kind === "unread") return `Not read · ${mentionLocation(r.source)}`;
    return r.written || "Review match";
  };

  const rowMeta = (r: MentionRowData) => {
    if (r.kind === "date") {
      if (r.decision?.reading) return r.decision.reading;
      return r.readings.length > 1 ? `${r.readings.length} readings` : (r.readings[0] ?? "");
    }
    if (r.kind === "name") {
      if (r.decision?.person) return r.decision.person.name;
      if (r.candidates.length === 1) return r.candidates[0].name;
      if (r.candidates.length > 1) return `${r.candidates.length} possible`;
      return "No one offered";
    }
    return "";
  };

  return (
    <Workspace
      id="analysis-mentions"
      limits={{ left: { def: 255 }, right: { def: 375, min: 300 } }}
      reveal={{ right: selected?.id }}
      left={narrow ? undefined : { title: "Names and dates", content: left }}
      right={!narrow && review && !identifiersOpen ? { title: "Review match", content: review } : undefined}
    >
      <Toolbar>
        {reviewOnly ? (
          <Button size="small" onClick={() => setView({ row: "" })}>Back to list</Button>
        ) : (
          <strong>Names and dates</strong>
        )}
        {id && <span role="status">{current?.state}</span>}
        {id && !reviewOnly && !identifiersOpen && groupsQuery.isSuccess && (
          <span>{remaining} to review{source ? " in scan" : ""}</span>
        )}
        {activeGroup && !reviewOnly && !identifiersOpen && <span className="muted">{groupLabel(activeGroup)}</span>}
        {id && !reviewOnly && (
          <Button size="small" onClick={() => setIdentifiersOpen((open) => !open)}>
            {identifiersOpen ? "Back to names and dates" : "Preview other candidates"}
          </Button>
        )}
        {isActiveJob(current) && (
          <Button size="small" disabled={control.isPending} onClick={() => control.mutate("cancel")}>Cancel</Button>
        )}
        {sources.some((s) => s.can_retry ?? s.state === "failed") && (
          <Button size="small" disabled={control.isPending} onClick={() => control.mutate("retry")}>Retry</Button>
        )}
        {id && !reviewOnly && !identifiersOpen && (
          <>
            <Button
              size="small"
              disabled={!current || isActiveJob(current) || findNext.isPending}
              loading={findNext.isPending}
              onClick={() => findNext.mutate({ after: selected?.id ?? 0, group, source, view })}
            >
              Next to review
            </Button>
            <Select
              size="small"
              aria-label="Review status"
              value={status}
              options={STATUS_FILTER_OPTIONS}
              onChange={(nextStatus: MentionStatusFilter) => {
                setPicked([]);
                setView({ status: nextStatus, cursor: "0", row: "" });
              }}
            />
          </>
        )}
      </Toolbar>

      <div className="an-body">
        <Alert
          type="info"
          title="Limited name matching"
          description="This scan finds only names and aliases already approved in this case. It does not identify unknown people or establish who sent or received an email from its text. The preview lists matches from stored email headers separately."
        />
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
            {narrow && left}
            {!id && (
              <Empty description="Select PDF, Word, HTML, Markdown or email documents in Evidence and choose Find names and dates.">
                <RefLink to={`/c/${encodeURIComponent(code)}/evidence`}>Open evidence</RefLink>
              </Empty>
            )}
            {(job.isLoading || rowsQuery.isLoading) && <Spin />}

            {bulkParty && eligibleIds.length > 0 && (
              <div className="di-bulk-bar" role="region" aria-label="Bulk review for single person">
                <Checkbox
                  checked={validPicked.length > 0 && validPicked.length === eligibleIds.length}
                  indeterminate={validPicked.length > 0 && validPicked.length < eligibleIds.length}
                  onChange={(e) => setPicked(e.target.checked ? eligibleIds : [])}
                >
                  Select {eligibleIds.length} shown for {bulkParty.name}
                </Checkbox>
                {validPicked.length > 0 && (
                  <Space wrap size={6}>
                    <Button
                      size="small"
                      type="primary"
                      loading={bulk.isPending}
                      onClick={() => bulk.mutate("link")}
                    >
                      This is {bulkParty.name} ({validPicked.length})
                    </Button>
                    <Button
                      size="small"
                      loading={bulk.isPending}
                      title="Marks selected rows as none of these people without ruling out the name for future scans"
                      onClick={() => bulk.mutate("none_of_them")}
                    >
                      None of these ({validPicked.length})
                    </Button>
                  </Space>
                )}
              </div>
            )}

            {rows.map((r, index) => {
              const canPick = !!bulkParty && !staleIds.has(r.source.item) && isBulkEligible(r, bulkParty.id);
              const seg = segmentLabel(r.segment);
              return (
                <div key={r.id} className={canPick ? "di-pick-row" : undefined}>
                  {canPick && (
                    <Checkbox
                      aria-label={`Select match ${r.written} at ${r.source.label} ${mentionLocation(r.source)}`}
                      checked={validPicked.includes(r.id)}
                      onChange={(e) =>
                        setPicked((prev) => (e.target.checked ? [...prev, r.id] : prev.filter((x) => x !== r.id)))
                      }
                    />
                  )}
                  <ListRow
                    withLinks
                    id={`mention-row-${r.id}`}
                    selected={selected?.id === r.id}
                    title={rowTitle(r)}
                    meta={rowMeta(r)}
                    trailing={statusLabel(r.status)}
                    secondary={
                      <>
                        <RefLink to={mentionSourceUrl(code, r)}>{r.source.label}</RefLink>
                        {" · "}{mentionLocation(r.source)}
                        {seg && ` · ${seg}`}
                        {r.kind !== "unread" && r.snippet.text && ` · ${r.snippet.before}${r.snippet.text}${r.snippet.after}`}
                      </>
                    }
                    onKeyDown={(event) => {
                      if (narrow || !["ArrowDown", "ArrowUp"].includes(event.key)) return;
                      const next = rows[index + (event.key === "ArrowDown" ? 1 : -1)];
                      if (!next) return;
                      event.preventDefault();
                      document.getElementById(`mention-row-${next.id}`)?.focus();
                      setView({ row: String(next.id) }, true);
                    }}
                    onClick={() => setView({ row: String(r.id) })}
                  />
                </div>
              );
            })}

            {id && !rows.length && !error && page && (
              <Empty
                description={
                  isActiveJob(current)
                    ? "Scanning documents for approved case names and dates…"
                    : status !== "all" || group || cursor !== "0"
                      ? "No matching rows for this filter."
                      : "No approved case names or dates were found in the selected documents."
                }
              />
            )}

            <div className="an-pad">
              <Space>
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
              </Space>
            </div>
          </>
        )}
      </div>
    </Workspace>
  );
}
