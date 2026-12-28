import type { FacetField, FacetValue } from "@caseorg/ui/lists/FilterBar";
import { relevanceLabel } from "./bulkCoding";
import { PROCESSING, RELEVANCE, type evidenceResults, type Side } from "./evidenceList";
import { PRIVILEGE } from "./fileViews";
import { kindLabel } from "./kinds";

/** `optional`: a flag only some products raise; its row is shown once an item carries it. */
const FLAG_FILTERS: { value: string; label: string; optional?: boolean }[] = [
  { value: "any", label: "Any review flag" },
  { value: "none", label: "No review flag" },
  { value: "privilege_disputed,privilege_potential", label: "Privilege to review" },
  { value: "restricted", label: "Restricted" },
  { value: "family_hold", label: "Related item tagged" },
  { value: "source_changed", label: "Source changed", optional: true },
];

/** The Files filters the address holds, one value per key. */
export interface FileFilters {
  kind: string; flag: string; processing: string; linked: boolean; tag: string; relevance: string;
}

export function readFileFilters(params: URLSearchParams): FileFilters {
  return {
    kind: params.get("kind") ?? "", flag: params.get("flag") ?? "", processing: params.get("processing") ?? "",
    linked: params.get("linked") === "1", tag: params.get("tag") ?? "", relevance: params.get("relevance") ?? "",
  };
}

/** Each filter that is on, in words. */
export function filterNames(f: FileFilters): string[] {
  return [
    f.kind && kindLabel(f.kind),
    f.flag && (FLAG_FILTERS.find((x) => x.value === f.flag)?.label ?? f.flag),
    f.processing && (PROCESSING.find((p) => p.value === f.processing)?.label ?? f.processing),
    f.linked ? "Has related evidence" : "",
    f.relevance && relevanceLabel(f.relevance),
    f.tag && `Tag: ${f.tag}`,
  ].filter(Boolean);
}

/** The "+ Filter" fields with how many rows each choice would show. The URL keeps one value per key, so each field is
 * single-select. Privilege is always on (default: not marked privileged): its pill says what the list leaves out. */
export function fileFacets({ filters: f, results, side, sideCount, coded, uploads, olderUpload }: {
  filters: FileFilters; results: ReturnType<typeof evidenceResults>; side: Side; sideCount: Record<Side, number>;
  /** Tags and relevance are loaded. */
  coded: boolean;
  uploads?: FacetField; olderUpload?: number;
}): { fields: FacetField[]; value: FacetValue } {
  const { kinds, tags, linkedCount, flagCount, processingCount, relevanceCount } = results;
  const option = (value: string, label: string, count?: number) => ({ value, label, count });
  const fields: FacetField[] = [
    { key: "view", label: "Privilege", section: "Privilege", multiple: false,
      options: PRIVILEGE.map((p) => option(p.value, p.label, sideCount[p.value])) },
    ...(uploads ? [uploads] : []),
    { key: "linked", label: "Connections", section: "Connections", multiple: false,
      options: [option("1", "Has related evidence", linkedCount)] },
    { key: "flag", label: "Review flag", section: "Review", multiple: false,
      options: FLAG_FILTERS.filter((x) => !x.optional || flagCount(x.value) || f.flag === x.value)
        .map((x) => option(x.value, x.label, flagCount(x.value))) },
    { key: "relevance", label: "Relevance", section: "Review", multiple: false,
      options: RELEVANCE.filter((r) => (coded && relevanceCount(r.value)) || f.relevance === r.value)
        .map((r) => option(r.value, r.label, coded ? relevanceCount(r.value) : undefined)) },
    { key: "processing", label: "Processing", section: "Review", multiple: false,
      options: PROCESSING.filter((p) => processingCount(p.value) || f.processing === p.value)
        .map((p) => option(p.value, p.label, processingCount(p.value))) },
    { key: "kind", label: "Kind", section: "Kind", multiple: false, options: kinds.map(([k, n]) => option(k, kindLabel(k), n)) },
    { key: "tag", label: "Tag", section: "Tags", multiple: false, options: tags.map(([name, n]) => option(name, name, n)) },
  ];
  const one = (value: string) => (value ? [value] : []);
  return {
    fields,
    value: {
      view: [side], upload: olderUpload !== undefined ? [String(olderUpload)] : [], linked: f.linked ? ["1"] : [],
      flag: one(f.flag), relevance: one(f.relevance), processing: one(f.processing), kind: one(f.kind), tag: one(f.tag),
    },
  };
}
