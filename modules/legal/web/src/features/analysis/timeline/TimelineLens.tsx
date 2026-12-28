import { Select } from "antd";
import { DateWindow, DisplayGroup, DisplayMenu, PillPopover } from "@caseorg/core-web/features/chronology/viewBar";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { CompareCases } from "../AnalysisLayout";
import { LENSES, type Dimension, type Lens, type TimelineRequest } from "./api";

type Choice = { value: string; label: string };

interface Props {
  req: TimelineRequest;
  onChange: (changes: Partial<TimelineRequest>) => void;
  claims: Choice[];
  incidents: Choice[];
  parties: Choice[];
  loading: { claims: boolean; incidents: boolean; parties: boolean };
  /** What the chosen events are about, e.g. "A12 · Notice of the defect". */
  target?: string;
}

const DIMENSIONS: { value: Dimension; label: string }[] = [
  { value: "occurrence", label: "When it happened" },
  { value: "statement", label: "When it was said" },
  { value: "reported", label: "Reported about" },
];

const DIMENSION_HELP: Record<Dimension, string> = {
  occurrence: "Items sit at the date they describe.",
  reported: "Show each account at the date it reports, including statements made later. Unknown dates stay undated.",
  statement: "Accounts sit at the date the statement was made; the date it describes is shown beside it.",
};

/** The second choice a lens needs, e.g. which allegation. */
const TARGETS = {
  claim: { label: "Allegation", placeholder: "Choose an allegation", none: "No allegations in this case" },
  incident: { label: "Incident", placeholder: "Choose an incident", none: "No incidents in this case" },
  party: { label: "Person or organisation", placeholder: "Choose a person or organisation", none: "No people recorded in this case" },
} as const;

/** The timeline's filter bar: what it shows, what places an item, the dates, and Display (compared cases). */
export function TimelineLens({ req, onChange, claims, incidents, parties, loading, target }: Props) {
  const lens = LENSES.find((l) => l.value === req.lens)?.label ?? "Master chronology";
  const needs = req.lens === "claim" || req.lens === "incident" || req.lens === "party" ? req.lens : undefined;
  const choices = { claim: claims, incident: incidents, party: parties };
  const busy = { claim: loading.claims, incident: loading.incidents, party: loading.parties };
  const placed = req.lens !== "documents" && req.lens !== "procedure";
  return (
    <div className="vb-bar">
      <FilterBar label="Timeline filters" trailing={<>
        <span className="vb-lead">
          <PillPopover label="Show" value={target ? `${lens} · ${target}` : lens}>
            <DisplayGroup title="Show">
              <Select id="tl-lens" aria-label="Show" value={req.lens} options={LENSES} onChange={(v: Lens) => onChange({ lens: v })} />
              {needs && (
                <label className="vb-field"><span>{TARGETS[needs].label}</span>
                  <Select id={`tl-${needs}`} aria-label={TARGETS[needs].label} showSearch optionFilterProp="label"
                    placeholder={TARGETS[needs].placeholder} loading={busy[needs]} value={req[needs] ?? null}
                    options={choices[needs]} notFoundContent={TARGETS[needs].none}
                    onChange={(v: string) => onChange({ [needs]: v })} />
                </label>
              )}
              {req.lens === "cross" && req.compare.length === 0 && (
                <p className="vb-note">Choose at least one case to compare with, under Display.</p>
              )}
            </DisplayGroup>
          </PillPopover>
          {placed && (
            <span className="vb-pill" title={DIMENSION_HELP[req.dimension]}>
              <PickMenu label="Place by" value={req.dimension} options={DIMENSIONS} onChange={(v) => onChange({ dimension: v })} />
            </span>
          )}
        </span>
        <DateWindow from={req.from} to={req.to} onChange={(next) => onChange({ from: next.from, to: next.to })}
          note="Moving or zooming the timeline changes these dates too. Linked items outside them stay listed under the timeline." />
        <DisplayMenu on={req.compare.length > 0 || req.mode === "strict"}>
          <DisplayGroup title="Compare with cases" note="Kept when you open another analysis view.">
            <CompareCases />
          </DisplayGroup>
        </DisplayMenu>
      </>} />
    </div>
  );
}
