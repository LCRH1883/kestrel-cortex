import { Checkbox, Radio, Select } from "antd";
import { DateWindow, DisplayGroup, DisplayMenu } from "@caseorg/core-web/features/chronology/viewBar";
import { FilterBar, type FacetField } from "@caseorg/ui/lists/FilterBar";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { CompareCases } from "../AnalysisLayout";
import type { EdgeFamily, GraphNode, GraphRequest } from "../api";
import type { DisplayFilters } from "./displayFilters";
import { FAMILIES, KIND_LABEL } from "./model";
import { SavedViews, type SavedViewsProps } from "./SavedViews";

interface Props extends Omit<SavedViewsProps, "canSave"> {
  req: GraphRequest;
  onChange: (req: GraphRequest) => void;
  filters: DisplayFilters;
  onFilters: (changes: Record<string, string | undefined>) => void;
  /** Every record of the neighbourhood, and those the filters leave on the map. */
  all: GraphNode[];
  shown: GraphNode[];
  /** Incidents of this case and of compared cases: value incident:{id}. */
  incidents: { value: string; label: string }[];
  onFind: (id: string) => void;
}

const STEPS = [
  { value: "1", label: "1 step out" },
  { value: "2", label: "2 steps out" },
  { value: "3", label: "3 steps out" },
];
const SIDES = [
  { value: "ours", label: "Our side" },
  { value: "opposing", label: "Opposing" },
  { value: "neutral", label: "Neutral" },
];
const SOURCE_REVIEW = [
  { value: "reviewed", label: "Reviewed evidence use" },
  { value: "proposed", label: "Evidence use awaiting review" },
  { value: "recorded", label: "Recorded passage" },
];
const GROUPS = [
  { value: "", label: "Do not group" },
  { value: "incident", label: "Incident" },
  { value: "proceeding", label: "Case" },
  { value: "party", label: "Person or organisation" },
  { value: "issue", label: "Legal issue" },
];
const ALL_FAMILIES: EdgeFamily[] = FAMILIES.map((f) => f.value);

/** The map's filter bar: starting points, how far it goes, filters, dates, a record finder, and Display. */
export function MapBar(p: Props) {
  const { req, filters } = p;
  const set = (changes: Partial<GraphRequest>) => p.onChange({ ...req, ...changes });
  const rootLabel = (id: string) => {
    const known = p.incidents.find((i) => i.value === id)?.label;
    return known?.split(" · ")[0] ?? p.all.find((n) => n.id === id)?.label ?? id;
  };
  const records = (kind: GraphNode["kind"]) => p.all.filter((n) => n.kind === kind).map((n) => ({ value: n.id, label: n.label }));
  const types = [...new Set(p.all.flatMap((n) => (n.evidence_type ? [n.evidence_type] : [])))].sort();
  const one = (key: string, label: string, options: FacetField["options"]): FacetField =>
    ({ key, label, section: label, multiple: false, options });
  const fields: FacetField[] = [
    { key: "family", label: "Kind of connection", section: "Connections", multiple: true, options: FAMILIES },
    { key: "review", label: "Review", section: "Connections", multiple: false, options: [{ value: "reviewed", label: "Reviewed only" }] },
    one("party", "Party and connected records", records("party")),
    one("side", "Participating party side", SIDES),
    one("element", "Element and connected records", records("element")),
    one("evidenceType", "Evidence file type", types.map((v) => ({ value: v, label: v }))),
    one("sourceStatus", "Source review", SOURCE_REVIEW),
  ];
  const display = ["party", "side", "element", "evidenceType", "sourceStatus"] as const;
  const view = p.views?.find((v) => v.id === p.viewId);
  const filtering = req.families.length > 0 || req.review === "reviewed" || display.some((k) => filters[k]) || !!filters.dateFrom || !!filters.dateTo;

  return (
    <div className="vb-bar mp-bar">
      <FilterBar label="Map filters" fields={fields}
        value={{
          family: req.families, review: req.review === "reviewed" ? ["reviewed"] : [],
          ...Object.fromEntries(display.map((k) => [k, filters[k] ? [filters[k]] : []])),
        }}
        onChange={(next, key) => {
          if (key === "family") {
            const chosen = ALL_FAMILIES.filter((f) => next.family?.includes(f));
            set({ families: chosen.length === ALL_FAMILIES.length ? [] : chosen });
          } else if (key === "review") set({ review: next.review?.length ? "reviewed" : "all" });
          else p.onFilters({ [key]: next[key]?.[0] });
        }}
        pills={[
          ...(view ? [{ key: "view", text: `View: ${view.name}`, onRemove: p.onCloseView }] : []),
          ...req.roots.map((r) => ({
            key: r, text: `Start from: ${rootLabel(r)}`, onRemove: () => set({ roots: req.roots.filter((x) => x !== r) }),
          })),
        ]}
        onClearAll={filtering ? () => {
          p.onFilters(Object.fromEntries([...display, "dateFrom", "dateTo", "family", "review"].map((k) => [k, undefined])));
        } : undefined}
        trailing={<>
          <span className="vb-lead mp-lead">
            <span className="vb-pill">
              <PickMenu label="Show" hideLabel value={String(req.depth)} options={STEPS} onChange={(v) => set({ depth: Number(v) })} />
            </span>
            <Select className="mp-add-root" showSearch optionFilterProp="label" placeholder="+ Starting point"
              aria-label="Add an incident as a starting point" value={null} popupMatchSelectWidth={false}
              title="Add an incident. Or select a record on the map and choose Expand" notFoundContent="No other incidents in this case"
              options={p.incidents.filter((i) => !req.roots.includes(i.value))}
              onChange={(v: string | null) => v && set({ roots: [...req.roots, v] })} />
          </span>
          <Select className="mp-find" showSearch optionFilterProp="label" placeholder="Find" aria-label="Find a record"
            value={null} popupMatchSelectWidth={false} notFoundContent="No record on the map"
            options={p.shown.map((n) => ({ value: n.id, label: `${KIND_LABEL[n.kind]} · ${n.label}` }))}
            onChange={(id: string | null) => id && p.onFind(id)} />
          <DateWindow from={filters.dateFrom} to={filters.dateTo} note="Only events are filtered by date."
            onChange={(next) => p.onFilters({ dateFrom: next.from, dateTo: next.to })} />
          <DisplayMenu on={!!filters.group || req.include_rejected || req.compare.length > 0 || req.mode === "strict"}>
            <SavedViews {...p} canSave={req.roots.length > 0} />
            <DisplayGroup title="Group by">
              <Radio.Group aria-label="Group map and table by" value={filters.group ?? ""} options={GROUPS}
                onChange={(e) => p.onFilters({ group: e.target.value || undefined })} />
            </DisplayGroup>
            <DisplayGroup title="Connections">
              <Checkbox checked={req.include_rejected} disabled={req.review === "reviewed"}
                onChange={(e) => set({ include_rejected: e.target.checked })}>Show rejected connections</Checkbox>
            </DisplayGroup>
            <DisplayGroup title="Compare with cases" note="Kept when you open another analysis view.">
              <CompareCases />
            </DisplayGroup>
          </DisplayMenu>
        </>} />
    </div>
  );
}
