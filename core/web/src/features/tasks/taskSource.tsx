import { LinkOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, correspondenceUrl, draftUrl, propositionUrl, readerUrl } from "@caseorg/ui/links/urls";
import type { Task, TaskSourceKind } from "./types";

/** Where a task's source lives when the server gave no `source_url`: built from the ids it carries. */
function derivedSourceUrl(task: Task): string | null {
  const code = task.proceeding;
  if (!code) return null;
  const claim = task.claim_local_id ? claimUrl(code, task.claim_local_id) : null;
  const evidence = task.evidence_label ? readerUrl(code, task.evidence_label, null, null, { anchor: task.anchor_id }) : null;
  const draft = task.draft_id != null ? draftUrl(code, task.draft_id) : null;
  const corr = task.correspondence_label ? correspondenceUrl(code, task.correspondence_label) : null;
  const byKind: Partial<Record<TaskSourceKind, string | null>> = {
    claim,
    evidence,
    snippet: evidence,
    comment: evidence,
    draft,
    correspondence: corr,
  };
  return byKind[task.source_kind] ?? claim ?? evidence ?? draft ?? corr;
}

/**
 * Where a task's source opens. An analysis gap on a proposition ("P8") opens that proposition in the
 * matrix; otherwise the server's `source_url`, else a URL built from the ids the task carries.
 */
export function sourceUrl(task: Task): string | null {
  if (task.target_kind === "prop" && task.proceeding && /^P\d+$/.test(task.source_label)) {
    return propositionUrl(task.proceeding, task.source_label);
  }
  return task.source_url || derivedSourceUrl(task);
}

/** What a task is about: a link when the task carries enough to locate its source. */
export function TaskSource({ task }: { task: Task }) {
  const label = task.source_label || task.source_url;
  if (!label) return null;
  const url = sourceUrl(task);
  if (!url) return <span title={label}>{label}</span>;
  return <RefLink to={url} title={`Open ${label}`}>{label}</RefLink>;
}

/** The items a task was made from, one link a line. */
export function TaskSources({ task }: { task: Task }) {
  const reviews = task.review_sources ?? [];
  const own = task.source_url || (!reviews.length && task.source_label);
  if (!own && !reviews.length) return <span className="muted">Not linked to an item.</span>;
  return (
    <ul className="task-sources">
      {reviews.map((source) => (
        <li key={source.url}><LinkOutlined aria-hidden /><RefLink to={source.url}>{source.label}</RefLink></li>
      ))}
      {own && (
        <li>
          <LinkOutlined aria-hidden /><TaskSource task={task} />
          {task.source_kind && <span className="muted">{task.source_kind}</span>}
        </li>
      )}
    </ul>
  );
}
