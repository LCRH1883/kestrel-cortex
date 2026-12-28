import { Select } from "antd";
import { useEffect, useState } from "react";
import { DateWindow, DisplayGroup, DisplayMenu } from "@caseorg/core-web/features/chronology/viewBar";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { CompareCases } from "../AnalysisLayout";
import type { StorylineRequest } from "./api";
import type { StorylineFocus } from "./types";

type Choice = { value: string; label: string };

const KINDS: { value: StorylineFocus; label: string; name: string; placeholder: string; none: string }[] = [
  { value: "party", label: "Person", name: "Person or organisation", placeholder: "Choose a person or organisation", none: "Nothing recorded in this case" },
  { value: "incident", label: "Incident", name: "Incident", placeholder: "Choose an incident", none: "Nothing recorded in this case" },
  { value: "pattern", label: "Pattern", name: "Pattern", placeholder: "Choose a pattern", none: "No patterns in this case yet" },
];

/** The storyline's filter bar: who or what it follows, the dates, and Display (compared cases). */
export function StorylineBar({ req, choices, count, onFocus, onWindow }: {
  req: StorylineRequest;
  choices: Record<StorylineFocus, Choice[]>;
  /** Items on the storyline, once it has loaded. */
  count?: number;
  onFocus: (kind: StorylineFocus, id?: string) => void;
  onWindow: (window: { from?: string; to?: string }) => void;
}) {
  const [kind, setKind] = useState<StorylineFocus>(req.focusKind ?? "party");
  useEffect(() => {
    if (req.focusKind) setKind(req.focusKind);
  }, [req.focusKind]);
  const shown = KINDS.find((k) => k.value === kind)!;
  return (
    <div className="vb-bar">
      <FilterBar label="Storyline filters" trailing={<>
        <span className="vb-lead">
          <PickMenu label="Follow" outlined value={kind} options={KINDS.map(({ value, label }) => ({ value, label }))} onChange={setKind} />
          <Select id="sl-focus" aria-label={shown.name} className="sl-focus" showSearch optionFilterProp="label"
            popupMatchSelectWidth={false} placeholder={shown.placeholder}
            value={req.focusKind === kind ? (req.focusId ?? null) : null} options={choices[kind]} notFoundContent={shown.none}
            onChange={(v: string) => onFocus(kind, v)} />
        </span>
        {count !== undefined && <span className="vb-count" role="status">{count} {count === 1 ? "event" : "events"}</span>}
        <DateWindow from={req.from} to={req.to} onChange={onWindow}
          note="Moving or zooming the storyline changes these dates too." />
        <DisplayMenu on={req.compare.length > 0 || req.mode === "strict"}>
          <DisplayGroup title="Compare with cases" note="Kept when you open another analysis view.">
            <CompareCases />
          </DisplayGroup>
        </DisplayMenu>
      </>} />
    </div>
  );
}
