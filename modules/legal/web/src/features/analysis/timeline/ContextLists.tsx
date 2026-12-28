import { CalendarOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import type { Dimension, TimelineItem } from "./api";
import { describesText, itemTags } from "./adapter";
import type { TimelineMenu } from "./timelineMenus";

interface Props {
  code: string;
  earlier: TimelineItem[];
  later: TimelineItem[];
  undated: TimelineItem[];
  dimension: Dimension;
  selected?: string;
  linked: Set<string>;
  onSelect: (id: string) => void;
  menu?: TimelineMenu;
}

/** What belongs to the view but has no place on the line: always shown, never silently dropped. */
export function ContextLists(p: Props) {
  if (!p.undated.length && !p.earlier.length && !p.later.length) return null;
  return (
    <div className="tl-context" role="group" aria-label="Context outside the timeline">
      <ContextList title="Undated" note="No date is recorded, so these have no place on the line." rows={p.undated} {...p} />
      <ContextList title="Earlier, outside the window" rows={p.earlier} {...p} />
      <ContextList title="Later, outside the window" rows={p.later} {...p} />
    </div>
  );
}

function ContextList({ title, note, rows, code, dimension, selected, linked, onSelect, menu }:
  Props & { title: string; note?: string; rows: TimelineItem[] }) {
  if (!rows.length) return null;
  return (
    <section className="tl-ctx" aria-label={title}>
      <h3 className="tl-ctx-head">
        {title} <span className="tl-ctx-count">{rows.length}</span> {note && <span className="tl-ctx-note">{note}</span>}
      </h3>
      <ul className="tl-ctx-rows">
        {rows.map((it) => {
          const isLinked = linked.has(it.id);
          const about = [...itemTags(it, dimension).filter((t) => t !== "undated"), describesText(it)].filter(Boolean).join(" · ");
          return (
            <li key={it.id} data-item={it.id} {...menu?.bind(it.id)}
              className={`tl-chip${selected === it.id ? " is-selected" : ""}${isLinked ? " is-linked" : ""}`}>
              {it.start ? (
                <RefLink className="tl-row-date" to={it.href ?? chronologyEventUrl(code, it.event_id!)} title="Open the source record">
                  {dateText(it.date_label)}
                </RefLink>
              ) : <CalendarOutlined aria-hidden />}
              <button type="button" aria-pressed={selected === it.id} title={[it.label, about].filter(Boolean).join("\n")}
                onClick={() => onSelect(it.id)}>
                {it.label}
                {isLinked && <span className="sr-only">, linked to the selection</span>}
              </button>
              {it.disputed && <span className="tl-tag tl-tag--disputed">Disputed</span>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
