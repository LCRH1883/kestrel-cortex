import { RefLink } from "@caseorg/ui/links/RefLink";
import { originalUrl } from "./evidenceData";
import type { FindingRepeat } from "./sourceReviewData";

export function RepeatedCitations({ id, repeats, files, newTab }: {
  id: number; repeats: FindingRepeat[]; files: { original_id: number; filename: string }[]; newTab?: boolean;
}) {
  if (!repeats.length) return null;
  const names = new Map(files.map((f) => [f.original_id, f.filename]));
  return <aside className="repeat-notice" aria-label="Repeated evidence"><h3>Repeated evidence</h3>
    <p>Check source independence before treating these citations as corroboration.</p>
    <ul>{repeats.map((group) => <li key={`${group.reason}-${group.original_ids.join("-")}`}>
      <strong>{group.label}</strong>
      <span className="repeat-links">{group.original_ids.map((source) =>
        <RefLink key={source} to={originalUrl(id, source)} newTab={newTab}>{names.get(source) || "Original"} · #{source}</RefLink>)}</span>
    </li>)}</ul>
  </aside>;
}
