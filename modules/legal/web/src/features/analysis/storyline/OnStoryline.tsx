import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { storylineTags } from "./StorylineCanvas";
import type { StorylineItem, StorylineResponse } from "./types";

/** Under the selected event: its lanes on this storyline and the recorded links that touch it. */
export function OnStoryline({ selected, data, byId, onSelect }: {
  selected: string;
  data?: StorylineResponse;
  byId: Map<string, StorylineItem>;
  onSelect: (id: string) => void;
}) {
  const lanes = [...(data?.items ?? []), ...(data?.undated ?? [])].filter((i) => i.id === selected);
  const links = (data?.links ?? []).filter((l) => l.from === selected || l.to === selected);
  const laneLabel = (id: string) => data?.lanes.find((l) => l.id === id)?.label ?? id;
  return (
    <PanelSection title="On this storyline">
      <PropertyList>
        {lanes.map((it) => (
          <Prop key={it.lane} label="Lane">{[...new Set([laneLabel(it.lane), ...storylineTags(it)])].join(" · ")}</Prop>
        ))}
      </PropertyList>
      {links.length > 0 && (
        <div className="tl-linked-list">
          <div className="cl-meta">Recorded links</div>
          {links.map((l) => {
            const other = byId.get(l.from === selected ? l.to : l.from);
            return (
              <button key={l.id} type="button" className="chr-rel" onClick={() => other && onSelect(other.id)} disabled={!other}>
                {l.from === selected ? "→ " : "← "}
                {l.label}: <span className="num">{dateText(other?.date_label)}</span> {other?.label}
              </button>
            );
          })}
        </div>
      )}
    </PanelSection>
  );
}
