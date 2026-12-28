import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { ReviewState } from "../map/ReviewState";
import { proponentName, type RelationRow } from "./api";

function relationEnds(r: RelationRow) {
  if (r.from_event && r.to_event) return { from: r.from_event, to: r.to_event };
  if (r.other && r.event_id !== undefined) {
    const self = { id: r.event_id, description: "", date_label: "" };
    return r.direction === "in" ? { from: r.other, to: self } : { from: self, to: r.other };
  }
  return null;
}

/** Recorded relationships between the incident's events: each someone's assertion, never a finding. */
export function Relations({ rows, memberIds, onSelect }: { rows?: RelationRow[]; memberIds: Set<number>; onSelect: (id: number) => void }) {
  const list = rows ?? [];
  const disputed = list.filter((r) => r.dispute_state === "disputed").length;
  const proposed = list.filter((r) => (r.review_status ?? "proposed") === "proposed").length;
  const digest = [disputed && `${disputed} disputed`, proposed && `${proposed} proposed`].filter(Boolean).join(", ");
  return (
    <PanelSection title="Relations" count={list.length} defaultOpen={false} extra={digest && <span className="inc-digest">{digest}</span>}>
      {list.length === 0 ? (
        <p className="an-pad an-none">No relationship recorded between these events.</p>
      ) : (
        <ul className="inc-plain an-pad">
          {list.map((r) => {
            const ends = relationEnds(r);
            const end = (e: { id: number; description: string; date_label: string }) =>
              memberIds.has(e.id) ? (
                <button type="button" className="tl-link" onClick={() => onSelect(e.id)}>
                  {e.date_label ? dateText(e.date_label) : `event ${e.id}`}
                </button>
              ) : (
                <span title={e.description}>{e.date_label ? dateText(e.date_label) : `event ${e.id}`} (outside the incident)</span>
              );
            return (
              <li key={r.id} className={`inc-rel${r.review_status === "reviewed" ? "" : " is-proposed"}`}>
                {ends ? (
                  <>
                    {end(ends.from)} <span className="muted">{r.kind_label} →</span> {end(ends.to)}
                  </>
                ) : (
                  r.kind_label
                )}
                <span className="inc-row-meta">
                  <ReviewState review={r.review_status ?? "proposed"} dispute={r.dispute_state === "disputed" ? "disputed" : undefined} />
                  <span>{proponentName(r.proponent) ? `Put forward by ${proponentName(r.proponent)}` : "Working hypothesis"}</span>
                </span>
                {r.explanation && <div className="cl-meta">{r.explanation}</div>}
              </li>
            );
          })}
        </ul>
      )}
      <p className="an-pad an-note">A relationship is someone’s recorded assertion, not a finding.</p>
    </PanelSection>
  );
}
