import { RefLink } from "@caseorg/ui/links/RefLink";
import { archiveTime, replayUrl } from "./archiveComparisonData";
import type { ArchiveManifest, ArchivePage } from "./importData";

function pagesByAddress(pages: ArchivePage[]) {
  const groups = new Map<string, ArchivePage[]>();
  for (const page of pages) {
    const group = groups.get(page.address_key);
    if (group) group.push(page);
    else groups.set(page.address_key, [page]);
  }
  return groups;
}

function CatalogEntries({ id, original, groups }: { id: number; original: number; groups: ArchivePage[][] }) {
  return <ul>{groups.map(visits => <li key={visits[0].number}>
    <span className="capture-address">{visits[0].url}</span>
    <ul>{visits.map(page => <li key={page.number}><RefLink to={replayUrl(id, original, page.number)}>
      Page {page.number} · {archiveTime(page.captured_at)}
    </RefLink></li>)}</ul>
  </li>)}</ul>;
}

export function ArchiveCatalogChanges({ id, baselineId, comparisonId, baseline, comparison }: {
  id: number; baselineId: number; comparisonId: number; baseline: ArchiveManifest; comparison: ArchiveManifest;
}) {
  const before = pagesByAddress(baseline.pages);
  const after = pagesByAddress(comparison.pages);
  const baselineOnly = [...before].filter(([address]) => !after.has(address)).map(([, visits]) => visits);
  const comparisonOnly = [...after].filter(([address]) => !before.has(address)).map(([, visits]) => visits);
  return <details className="provenance"><summary>Archive page lists · {baselineOnly.length} baseline-only · {comparisonOnly.length} comparison-only</summary>
    {(baseline.omitted_page_count > 0 || comparison.omitted_page_count > 0) &&
      <p>These counts cover the addresses in each archive’s replay list. Additional captures exceeded the page limit.</p>}
    {baselineOnly.length > 0 && <><h3>Only in the baseline archive</h3><CatalogEntries id={id} original={baselineId} groups={baselineOnly} /></>}
    {comparisonOnly.length > 0 && <><h3>Only in the comparison archive</h3><CatalogEntries id={id} original={comparisonId} groups={comparisonOnly} /></>}
    {!baselineOnly.length && !comparisonOnly.length && <p>Both archives list the same page addresses.</p>}
  </details>;
}
