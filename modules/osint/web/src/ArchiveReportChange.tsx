import { startTransition, useOptimistic, type FormEvent } from "react";
import { skipToken, useMutation, useMutationState, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { archiveTime, compareUrl, replayUrl, type Comparison, type ReportChange } from "./archiveComparisonData";
import { Dialog, Failure } from "./controls";
import { submit } from "./data";
import { originalUrl, originalsKey, originalsPath, type Original } from "./evidenceData";
import { comparisonUrl, type FileComparison } from "./fileComparisonData";
import { analysisUrl, findingsKey } from "./reportData";
import { emptyDraft, includeArchiveChanges, MAX_REPORT_FINDINGS, reportDraftKey, type ReportDraft } from "./reportDraft";

function CaptureCitation({ id, side, source }: { id: number; side: string; source: Comparison["left"] }) {
  return <div><dt>{side} capture</dt><dd>
    <RefLink newTab to={replayUrl(id, source.original_id, source.page.number)}>
      {source.filename} · v{source.version} · page {source.page.number}
    </RefLink>
    <time dateTime={source.page.captured_at}>{archiveTime(source.page.captured_at)}</time>
    <span className="capture-address">{source.page.url}</span>
  </dd></div>;
}

function FileCitation({ id, side, file, page }: { id: number; side: string; file: Original; page: number }) {
  return <div><dt>{side} file</dt><dd>
    <RefLink newTab to={originalUrl(id, file.id) + "&page=" + page}>
      {file.filename} · v{file.version} · #{file.id}{file.page_count > 0 && ` · page ${page}`}
    </RefLink>
    <time dateTime={file.captured_at}>{archiveTime(file.captured_at)}</time>
  </dd></div>;
}

function choiceLabel(change: ReportChange, data: Comparison | FileComparison) {
  const index = change.index;
  let detail = "";
  switch (change.kind) {
    case "text": {
      const row = data.text.changes[index];
      detail = row.after || row.before;
      break;
    }
    case "resource": if ("resources" in data) detail = data.resources.changes[index].url; break;
    case "link_added": if ("links" in data) detail = data.links.added[index]; break;
    case "link_removed": if ("links" in data) detail = data.links.removed[index]; break;
  }
  detail = detail.replace(/\s+/g, " ").trim();
  if (detail.length > 110) detail = detail.slice(0, 55) + "…" + detail.slice(-50);
  return detail ? `${change.title} · ${detail}` : change.title;
}

export function ArchiveReportChange({ id, data, selected: savedSelection, choose, refresh }: {
  id: number; data: Comparison | FileComparison; selected: string[]; choose: (keys: string[] | null) => void; refresh: () => void;
}) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const choices = data.report_changes;
  const files = "mode" in data;
  const [left, right, page, otherPage] = files
    ? [data.left.id, data.right.id, data.page, data.other_page]
    : [data.left.original_id, data.right.original_id, data.left.page.number, data.right.page.number];
  // Keep checkboxes responsive while the router saves the selection for Back and focus rechecks.
  const [selected, setSelected] = useOptimistic(savedSelection);
  function select(keys: string[]) {
    startTransition(() => {
      setSelected(keys);
      choose(keys);
    });
  }
  const draftKey = reportDraftKey(client, id);
  const { data: draft = emptyDraft } = useQuery<ReportDraft>({
    queryKey: draftKey, queryFn: skipToken, gcTime: Infinity,
  });
  const existing = new Set(draft.findings);
  const available = Math.max(0, MAX_REPORT_FINDINGS - existing.size);
  const byKey = new Map(choices.map(change => [change.key, change]));
  const inDraft = (change: ReportChange) => change.finding_id != null && existing.has(change.finding_id);
  const stale = selected.filter(key => !byKey.has(key));
  const pending = selected.filter(key => {
    const change = byKey.get(key);
    return change && !inDraft(change);
  });
  const checked = new Set(pending);
  const remaining = available - pending.length;
  const unselected = choices.filter(change => !inDraft(change) && !checked.has(change.key));
  const reportUrl = analysisUrl(id, "reports");
  // Focus rechecks can remount this dialog during a save. Track the request for this history entry.
  const mutationKey = [...draftKey, "add-changes", left, right, page, otherPage, location.key];
  const state = useMutationState({ filters: { mutationKey, exact: true }, select: mutation => mutation.state }).at(-1);
  const busy = state?.status === "pending";
  const currentDraft = () => client.getQueryCache().find({ queryKey: reportDraftKey(client, id), exact: true });
  const save = useMutation({
    mutationKey,
    onMutate: () => ({ draft: currentDraft(), href: window.location.href, entryKey: window.history.state?.key }),
    mutationFn: (change_keys: string[]) => submit<{ ids: number[] }>(
      `${originalsPath(id)}/${left}/` + (files ? "compare" : `wacz/pages/${page}/compare/findings`), "POST",
      { other_original: right, other_page: otherPage, ...(files ? { page } : {}), change_keys }),
    onSuccess: (result, _keys, origin) => {
      // Session changes remove the original cached draft, even if the same account signs in again.
      if (!origin?.draft || currentDraft() !== origin.draft) return;
      const comparison = files ? comparisonUrl(id, left, right, page, otherPage) : compareUrl(id, left, page, right, otherPage);
      void client.invalidateQueries({ queryKey: findingsKey(id) });
      for (const source of new Set([left, right])) {
        void client.invalidateQueries({ queryKey: [...originalsKey(id), source, "anchors"] });
      }
      if (!includeArchiveChanges(client, id, result.ids, comparison)) {
        throw new Error("The draft no longer has room for all selected changes.");
      }
      if (window.location.href === origin.href && window.history.state?.key === origin.entryKey) navigate(reportUrl);
    },
  });
  const canAdd = pending.length > 0 && !stale.length && remaining >= 0 && !busy;
  function add(e: FormEvent) {
    e.preventDefault();
    if (canAdd) save.mutate(pending);
  }
  return <Dialog title={files ? "Add file changes to report" : "Add archive changes to report"} close={() => choose(null)} busy={busy}>
    <form className="archive-change-form" onSubmit={add}>
      <fieldset className="plain-fields" disabled={busy}>
        <legend>Changes to include</legend>
        <div className="compact-actions">
          <button type="button" className="secondary" disabled={remaining <= 0 || unselected.length === 0}
            onClick={() => select([...selected, ...unselected.slice(0, remaining).map(c => c.key)])}>
            {unselected.length > remaining && remaining > 0 ? "Select up to limit" : "Select all"}
          </button>
          <button type="button" className="quiet" disabled={!pending.length && !stale.length} onClick={() => select([])}>Clear selection</button>
          <span role="status">{pending.length} selected · {Math.max(0, remaining)} of {MAX_REPORT_FINDINGS} spaces left</span>
        </div>
        {stale.length > 0 && <div role="alert">
          <p>The comparison changed. Review the current findings and remove unavailable selections to continue.</p>
          <button type="button" className="secondary" onClick={() => select(pending)}>Remove unavailable selections ({stale.length})</button>
        </div>}
        <ul className="archive-change-options">
          {choices.map(change => {
            const included = inDraft(change);
            const chosen = checked.has(change.key);
            return <li key={change.key}>
              <label className="check-line"><input type="checkbox" checked={included || chosen}
                disabled={included || (!chosen && remaining <= 0)} onChange={e =>
                  select(e.target.checked ? [...selected, change.key] : selected.filter(key => key !== change.key))} />
                <span>{choiceLabel(change, data)}{included && <small>Already in report</small>}</span>
              </label>
              <details><summary>Review finding</summary><p className="preserve">{change.body}</p></details>
            </li>;
          })}
        </ul>
      </fieldset>
      {available === 0 || remaining < 0 ? <p role="status">
        Choose fewer findings in the draft to make room. <RefLink to={reportUrl}>Open report draft</RefLink>
      </p> : choices.length > 0 && choices.every(inDraft) && <p><RefLink to={reportUrl}>Open report draft</RefLink></p>}
      <dl className="capture-response-pair">{files ? <>
        <FileCitation id={id} side="Baseline" file={data.left} page={page} />
        <FileCitation id={id} side="Comparison" file={data.right} page={otherPage} />
      </> : <>
        <CaptureCitation id={id} side="Baseline" source={data.left} />
        <CaptureCitation id={id} side="Comparison" source={data.right} />
      </>}</dl>
      {state?.status === "error" && <><Failure error={state.error} /><button type="button" className="quiet" onClick={refresh}>Refresh comparison</button></>}
      <footer className="form-actions"><button type="button" className="secondary" onClick={() => choose(null)} disabled={busy}>Cancel</button>
        <button className="primary" type="submit" disabled={!canAdd}>{busy ? "Adding…" : pending.length ?
          `Add ${pending.length} ${pending.length === 1 ? "change" : "changes"} to report` : "Add to report"}</button></footer>
    </form>
  </Dialog>;
}
