import type { UseInLinkedResult } from "@caseorg/api-client/linkedCases";
import type { EvidenceRelationship, EvidenceRow } from "@caseorg/api-client/api";
import { isDated, readingState, type FileView, type ProgressByLabel } from "./fileViews.ts";

export const PAGE_SIZE = 100;
export type Side = "court" | "privileged" | "all";

export function isPrivileged(row: EvidenceRow) {
  return !!row.flags?.some((f) => f.code === "privilege_asserted");
}

/** A direct link without a view should reveal its row, even for a privately tagged item. */
export function evidenceSide(view: string | null, selected?: EvidenceRow): Side {
  if (view === "all") return view;
  if (!selected && view === "privileged") return view;
  return selected && isPrivileged(selected) ? "privileged" : "court";
}

export function evidencePage(rows: EvidenceRow[], selected: string | undefined, page: string | null) {
  const index = selected ? rows.findIndex((r) => r.label === selected) : -1;
  if (index >= 0) return 1 + Math.floor(index / PAGE_SIZE);
  const requested = Number(page);
  if (!Number.isSafeInteger(requested) || requested < 1) return 1;
  return Math.min(requested, Math.max(1, Math.ceil(rows.length / PAGE_SIZE)));
}

export function matchesText(row: EvidenceRow, search: string) {
  const query = search.trim().toLowerCase();
  return !query || [row.label, row.title, row.received_from, row.version?.original_name]
    .some((field) => field?.toLowerCase().includes(query));
}

/** After a confirmed removal, drop the row and any links to it while the list refreshes. */
export function withoutEvidence(rows: EvidenceRow[], label: string) {
  const remaining = rows.filter((row) => row.label !== label);
  return remaining.map(linkPatch(label, remaining.filter((r) => r.related_labels?.includes(label)).map((r) => r.label), true));
}

/** Restrict a view to one visible item and its direct neighbours, with the item first. */
export function connectedRows(rows: EvidenceRow[], source: EvidenceRow | undefined) {
  if (!source) return [];
  const linked = new Set(source.related_labels);
  const result = rows.filter((r) => r.label !== source.label && linked.has(r.label));
  if (rows.some((r) => r.label === source.label)) result.unshift(source);
  return result;
}

export const PROCESSING: { value: string; label: string; statuses: string[] }[] = [
  { value: "ready", label: "Text ready", statuses: ["ready"] },
  { value: "working", label: "Processing", statuses: ["pending", "running"] },
  { value: "needs_review", label: "Needs review", statuses: ["needs_review"] },
  { value: "failed", label: "Failed", statuses: ["failed"] },
  { value: "unsupported", label: "Not readable yet", statuses: ["unsupported"] },
];

function matchesFlag(row: EvidenceRow, filter: string) {
  if (!filter) return true;
  const flags = row.flags ?? [];
  if (filter === "any") return flags.length > 0;
  if (filter === "none") return flags.length === 0;
  const codes = filter.split(",");
  return flags.some((flag) => codes.includes(flag.code));
}

/** Tags and relevance per visible label (from the review records, loaded beside the list). */
export type Coding = Record<string, { tags: string[]; relevance: string }>;

export const RELEVANCE: { value: string; label: string }[] = [
  { value: "relevant", label: "Relevant" },
  { value: "potentially_relevant", label: "Potentially relevant" },
  { value: "not_relevant", label: "Not relevant" },
  { value: "unreviewed", label: "Not reviewed" },
];

export const SORTS: { value: string; label: string }[] = [
  { value: "label", label: "Label" },
  { value: "received", label: "Newest received" },
  { value: "added", label: "Newest added" },
  { value: "title", label: "Title A–Z" },
  { value: "custom", label: "My own order" },
];

interface EvidenceFilters {
  related: string | null;
  source?: EvidenceRow;
  filter: string;
  flagFilter: string;
  kind: string;
  processing: string;
  linked: boolean;
  tag?: string;
  relevance?: string;
  sort?: string;
  /** Undefined while loading: a tag or relevance filter then matches nothing rather than everything. */
  coding?: Coding;
  /** The Files view tab (Not reviewed, Part-read, No date yet, one upload) and this person's reading progress. */
  view?: FileView;
  progress?: ProgressByLabel;
}

// One collator each: far faster than localeCompare per comparison on a large case.
const numeric = new Intl.Collator(undefined, { numeric: true });
const words = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });
const byLabel = (a: EvidenceRow, b: EvidenceRow) => numeric.compare(a.label, b.label);
const newestFirst = (a: string | null | undefined, b: string | null | undefined) =>
  a === b ? 0 : !a ? 1 : !b ? -1 : a < b ? 1 : -1;
const ORDER: Record<string, (a: EvidenceRow, b: EvidenceRow) => number> = {
  received: (a, b) => newestFirst(a.received_on, b.received_on) || byLabel(a, b),
  added: (a, b) => newestFirst(a.created_at, b.created_at) || byLabel(a, b),
  title: (a, b) => words.compare(a.title || a.version?.original_name || "", b.title || b.version?.original_name || "")
    || byLabel(a, b),
};

/** Order rows; in a group the file that defines it stays first. */
export function sortRows(rows: EvidenceRow[], sort: string | undefined, keepFirst?: string) {
  const order = sort && ORDER[sort];
  if (!order) return rows;
  const lead = keepFirst ? rows.filter((r) => r.label === keepFirst) : [];
  return [...lead, ...rows.filter((r) => r.label !== keepFirst).sort(order)];
}

/** A facet count previews replacing that filter while keeping all the others, the view and the group. */
export function evidenceResults(inSide: EvidenceRow[], filters: EvidenceFilters) {
  const { related, source, filter, flagFilter, kind, processing, linked, tag = "", relevance = "", sort, coding } = filters;
  const { view = {}, progress } = filters;
  const candidates = related ? connectedRows(inSide, source) : inSide;
  const rows: EvidenceRow[] = [];
  const flagRows: EvidenceRow[] = [];
  const kindCounts = new Map<string, number>();
  const processingCounts = new Map<string, number>();
  const tagCounts = new Map<string, number>();
  const relevanceCounts = new Map<string, number>();
  const uploadCounts = new Map<number, number>();
  let linkedCount = 0;

  for (const row of candidates) {
    if (!matchesText(row, filter)) continue;
    const status = row.version?.extraction?.status;
    const bucket = status && PROCESSING.find((p) => p.statuses.includes(status))?.value;
    const coded = coding?.[row.label];
    const checks: Record<string, boolean> = {
      kind: !kind || row.kind === kind,
      processing: !processing || bucket === processing,
      flag: matchesFlag(row, flagFilter),
      tag: !tag || !!coded?.tags.includes(tag),
      relevance: !relevance || (!!coded && coded.relevance === relevance),
      reading: !view.reading || readingState(progress, row.label) === view.reading,
      undated: !view.undated || !isDated(row),
      upload: view.upload === undefined || row.upload?.id === view.upload,
    };
    const allBut = (skip?: string) => Object.entries(checks).every(([name, ok]) => ok || name === skip);
    const hasLinks = !!row.related_labels?.length;
    if (hasLinks && allBut()) linkedCount++;
    if (linked && !hasLinks) continue;
    if (allBut("flag")) flagRows.push(row);
    if (row.kind && allBut("kind")) kindCounts.set(row.kind, (kindCounts.get(row.kind) ?? 0) + 1);
    if (bucket && allBut("processing")) processingCounts.set(bucket, (processingCounts.get(bucket) ?? 0) + 1);
    if (coded && allBut("tag")) for (const name of coded.tags) tagCounts.set(name, (tagCounts.get(name) ?? 0) + 1);
    if (coded && allBut("relevance")) relevanceCounts.set(coded.relevance, (relevanceCounts.get(coded.relevance) ?? 0) + 1);
    if (row.upload && allBut("upload")) uploadCounts.set(row.upload.id, (uploadCounts.get(row.upload.id) ?? 0) + 1);
    if (allBut()) rows.push(row);
  }
  // An active filter must remain available to turn off even when nothing matches.
  if (kind && !kindCounts.has(kind)) kindCounts.set(kind, 0);
  if (tag && !tagCounts.has(tag)) tagCounts.set(tag, 0);
  return {
    rows: sortRows(rows, sort, related ? source?.label : undefined),
    linkedCount,
    kinds: [...kindCounts.entries()].sort((a, b) => b[1] - a[1]),
    tags: [...tagCounts.entries()].sort((a, b) => words.compare(a[0], b[0])),
    flagCount: (value: string) => flagRows.filter((r) => matchesFlag(r, value)).length,
    processingCount: (value: string) => processingCounts.get(value) ?? 0,
    relevanceCount: (value: string) => relevanceCounts.get(value) ?? 0,
    uploadCount: (id: number) => uploadCounts.get(id) ?? 0,
  };
}

/** Start with the case list, independent of the current page and its filters. */
export function linkChoices(rows: EvidenceRow[], source: string, linked: string[], search: string) {
  const excluded = new Set([source, ...linked]);
  return rows.filter((row) => !row.area && !excluded.has(row.label) && matchesText(row, search));
}

type LinkRow = Pick<EvidenceRow, "label" | "related_labels" | "related_types">;

const reverse: Partial<Record<EvidenceRelationship, EvidenceRelationship>> = {
  supports: "supported_by", supported_by: "supports", attachment: "has_attachment", has_attachment: "attachment",
};

function connected(a: LinkRow, b: LinkRow) {
  return !!(a.related_labels?.includes(b.label) || b.related_labels?.includes(a.label));
}

/** A selection creates one connection per new neighbour of the chosen file. */
export function linkPlan(rows: EvidenceRow[], label: string) {
  const source = rows.find((r) => r.label === label);
  const existing = new Set<string>();
  const targets: string[] = [];
  if (source) {
    for (const row of rows) {
      if (row === source) continue;
      if (connected(source, row)) existing.add(row.label);
      else targets.push(row.label);
    }
  }
  return { source, targets, existing };
}

/** Apply a confirmed write on both ends without connecting the other files to each other. */
export function linkPatch(source: string, others: string[], remove: boolean, type?: EvidenceRelationship, existing: string[] = []) {
  const unchanged = new Set(existing);
  const targets = new Set(others);
  return <T extends LinkRow>(row: T): T => {
    if (row.label !== source && !targets.has(row.label)) return row;
    const links = new Set(row.related_labels);
    const types = { ...row.related_types };
    for (const label of row.label === source ? targets : [source]) {
      if (remove) {
        links.delete(label);
        delete types[label];
      } else {
        links.add(label);
        if (type && !unchanged.has(row.label === source ? label : row.label)) {
          types[label] = row.label === source ? type : reverse[type] ?? type;
        }
      }
    }
    return { ...row, related_labels: [...links].sort(), ...(row.related_types || type ? { related_types: types } : {}) };
  };
}

/** Preserve selection order across filters, but never offer a stale or repeated endpoint. */
export function pickedEvidence(rows: EvidenceRow[], labels: string[]) {
  const available = new Map(rows.filter((r) => !r.area).map((r) => [r.label, r]));
  const picked = [...new Set(labels)].flatMap((label) => available.get(label) ?? []);
  const [first, second] = picked;
  const linked = picked.length === 2 && connected(first, second);
  return { picked, linked };
}

/** Report each outcome separately. A partial batch must not look like a successful copy. */
export function sharingOutcome(result: UseInLinkedResult, target: string) {
  const { sent, already, missing, warnings } = result;
  const list = (labels: string[]) => labels.length <= 3 ? labels.join(", ") : `${labels.length} items`;
  const notes = Object.entries(warnings).flatMap(([label, reasons]) => reasons.map((reason) => `${label} — ${reason}`));
  const copiedText = sent.length > 3
    ? `Copied ${sent.length} items to ${target}.`
    : sent.length > 0 && `Copied ${sent.map((c) => `${c.from_label} → ${c.to_label}`).join(", ")} in ${target}.`;
  return {
    level: missing.length || notes.length ? "warning" : sent.length ? "success" : "info",
    text: [
      copiedText,
      already.length && `${list(already)} ${already.length === 1 ? "was" : "were"} already available in ${target}.`,
      missing.length && `Unavailable in this case — ${list(missing)}.`,
      ...notes,
    ].filter(Boolean).join(" "),
  } as const;
}

/** The evidence on one side of the privilege line (the three case-total views). */
export function sideRows(all: EvidenceRow[], side: Side) {
  if (side === "all") return all;
  if (side === "privileged") return all.filter(isPrivileged);
  return all.filter((r) => !isPrivileged(r));
}

/** How many items a saved view shows now (its tab count); undefined while tags and relevance are still loading. */
export function viewCount(all: EvidenceRow[], view: FileView & {
  side: Side; q?: string; kind?: string; flag?: string; processing?: string; linked?: boolean; related?: string;
  tag?: string; relevance?: string;
}, coding?: Coding, progress?: ProgressByLabel): number | undefined {
  if ((view.tag || view.relevance) && !coding) return undefined;
  const related = view.related ?? null;
  return evidenceResults(sideRows(all, view.side), {
    related, source: related ? all.find((r) => r.label === related) : undefined, filter: view.q ?? "",
    flagFilter: view.flag ?? "", kind: view.kind ?? "", processing: view.processing ?? "", linked: !!view.linked,
    tag: view.tag, relevance: view.relevance, coding,
    view: { reading: view.reading, undated: view.undated, upload: view.upload }, progress,
  }).rows.length;
}
