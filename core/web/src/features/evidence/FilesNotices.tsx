import { LinkOutlined, UploadOutlined } from "@caseorg/ui/icons";
import { Alert, Button } from "antd";
import type { EvidenceRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { EmptyState } from "@caseorg/ui/shell/parts";

interface Loading { isError: boolean; refetch: () => unknown }

/** What could not be loaded, each with its own Retry. `error` stops the list; `warning` only leaves something out. */
export function LoadProblems({ of }: { of: { query: Loading; error?: string; warning?: string }[] }) {
  return of.filter((p) => p.query.isError).map(({ query, error, warning }) => (
    <Alert key={warning ?? "list"} type={warning ? "warning" : "error"} showIcon className="ev-load-problem" title={warning ?? error}
      action={<Button size="small" onClick={() => void query.refetch()}>Retry</Button>} />
  ));
}

/** Above the list while it shows one file and what is linked to it. */
export function LinkedGroupBar({ source, loading, detailsUrl, onExit }: {
  source?: EvidenceRow; loading: boolean; detailsUrl: (label: string) => string; onExit: () => void;
}) {
  return (
    <div className="ev-focus">
      <LinkOutlined aria-hidden />
      {source ? <>
        <span>Direct links to <RefLink className="mono" to={detailsUrl(source.label)}>{source.label}</RefLink></span>
        <span className="ev-focus-title" title={source.title}>{source.title}</span>
      </> : <span>{loading ? "Loading group…" : "Group unavailable"}</span>}
      <Button size="small" type="text" onClick={onExit}>Exit group</Button>
    </div>
  );
}

/** The list with nothing in it: a case with no files, a filter that finds none, or an empty view. */
export function FilesEmpty({ none, filtered, missingGroup, onAdd, onClear, onShowAll }: {
  none: boolean; filtered: boolean; missingGroup: boolean; onAdd: () => void; onClear: () => void; onShowAll?: () => void;
}) {
  if (none) return (
    <EmptyState title="No evidence yet" actions={
      <Button type="primary" icon={<UploadOutlined aria-hidden />} onClick={onAdd}>Add files</Button>}>
      Files, emails and photos you add appear here, each with its own evidence number.
    </EmptyState>
  );
  return (
    <EmptyState title={missingGroup ? "The file for this group is unavailable in this case" :
      filtered ? "No items match these filters" : "No items in this view"}
      actions={filtered ? <Button onClick={onClear}>Clear filters</Button> :
        onShowAll && <Button onClick={onShowAll}>Show all evidence</Button>} />
  );
}
