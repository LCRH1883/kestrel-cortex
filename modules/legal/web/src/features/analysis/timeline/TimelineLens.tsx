import { Input, Segmented, Select } from "antd";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { TextAction } from "../../claims/ui";
import { LENSES, type Dimension, type Lens, type TimelineRequest } from "./api";

interface Props {
  req: TimelineRequest;
  onChange: (changes: Partial<TimelineRequest>) => void;
  claims: { value: string; label: string }[];
  incidents: { value: string; label: string }[];
  parties: { value: string; label: string }[];
  loading: { claims: boolean; incidents: boolean; parties: boolean };
}

const DIMENSION_HELP: Record<Dimension, string> = {
  occurrence: "Items sit at the date they describe.",
  statement: "Accounts sit at the date the statement was made; the date it describes is shown beside it.",
};

/** Left panel: lens and its picker, dimension and window (compared cases are in the analysis tab bar). */
export function TimelineLens({ req, onChange, claims, incidents, parties, loading }: Props) {
  return (
    <div className="mp-filters tl-lens">
      <PanelSection title="Lens">
        <div className="an-pad mp-field">
          <label className="cl-meta" htmlFor="tl-lens">
            Show
          </label>
          <Select
            id="tl-lens"
            size="small"
            style={{ width: "100%" }}
            value={req.lens}
            options={LENSES}
            onChange={(v: Lens) => onChange({ lens: v })}
          />
          {req.lens === "claim" && (
            <>
              <label className="cl-meta" htmlFor="tl-claim">
                Allegation
              </label>
              <Select
                id="tl-claim"
                size="small"
                showSearch
                optionFilterProp="label"
                placeholder="Choose an allegation"
                style={{ width: "100%" }}
                loading={loading.claims}
                value={req.claim ?? null}
                options={claims}
                notFoundContent="No allegations in this case"
                onChange={(v: string) => onChange({ claim: v })}
              />
            </>
          )}
          {req.lens === "incident" && (
            <>
              <label className="cl-meta" htmlFor="tl-incident">
                Incident
              </label>
              <Select
                id="tl-incident"
                size="small"
                showSearch
                optionFilterProp="label"
                placeholder="Choose an incident"
                style={{ width: "100%" }}
                loading={loading.incidents}
                value={req.incident ?? null}
                options={incidents}
                notFoundContent="No incidents in this case"
                onChange={(v: string) => onChange({ incident: v })}
              />
            </>
          )}
          {req.lens === "party" && (
            <>
              <label className="cl-meta" htmlFor="tl-party">
                Person or organisation
              </label>
              <Select
                id="tl-party"
                size="small"
                showSearch
                optionFilterProp="label"
                placeholder="Choose a person or organisation"
                style={{ width: "100%" }}
                loading={loading.parties}
                value={req.party ?? null}
                options={parties}
                notFoundContent="No people recorded in this case"
                onChange={(v: string) => onChange({ party: v })}
              />
            </>
          )}
          {req.lens === "cross" && req.compare.length === 0 && (
            <p className="an-note">Choose at least one case to compare with: Compare, right of the analysis tabs.</p>
          )}
        </div>
      </PanelSection>

      <PanelSection title="Dates">
        <div className="an-pad mp-field">
          <span className="cl-meta" id="tl-dim-label">
            Place items by
          </span>
          <Segmented
            size="small"
            aria-labelledby="tl-dim-label"
            value={req.dimension}
            onChange={(v) => onChange({ dimension: v as Dimension })}
            options={[
              { value: "occurrence", label: "When it happened" },
              { value: "statement", label: "When it was said" },
            ]}
          />
          <p className="an-note">{DIMENSION_HELP[req.dimension]}</p>
          <span className="cl-meta" id="tl-window-label">
            Window
          </span>
          <div className="tl-window" role="group" aria-labelledby="tl-window-label">
            <Input
              size="small"
              type="date"
              aria-label="Window from"
              value={req.from ?? ""}
              max={req.to}
              onChange={(e) => onChange({ from: e.target.value || undefined })}
            />
            <Input
              size="small"
              type="date"
              aria-label="Window to"
              value={req.to ?? ""}
              min={req.from}
              onChange={(e) => onChange({ to: e.target.value || undefined })}
            />
          </div>
          {(req.from || req.to) && (
            <TextAction onClick={() => onChange({ from: undefined, to: undefined })}>Show all dates</TextAction>
          )}
          <p className="an-note">
            Panning or zooming the timeline moves the window. Linked items outside it stay listed under the timeline;
            undated items are always listed.
          </p>
        </div>
      </PanelSection>
    </div>
  );
}
