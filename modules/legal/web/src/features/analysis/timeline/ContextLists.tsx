import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { ListRow } from "@caseorg/ui/shell/parts";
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

/** Context that is linked to the lens but has no place in the window: always shown, never silently dropped. */
export function ContextLists(p: Props) {
  return (
    <div className="tl-context" aria-label="Context outside the timeline">
      <ContextList title="Earlier, outside the window" empty="Nothing earlier." rows={p.earlier} {...p} />
      <ContextList title="Later, outside the window" empty="Nothing later." rows={p.later} {...p} />
      <ContextList
        title="Undated"
        empty="No undated items."
        note="No date is recorded, so these have no place on the line."
        rows={p.undated}
        {...p}
      />
    </div>
  );
}

function ContextList({
  title,
  empty,
  note,
  rows,
  code,
  dimension,
  selected,
  linked,
  onSelect,
  menu,
}: Props & { title: string; empty: string; note?: string; rows: TimelineItem[] }) {
  return (
    <section className="tl-ctx" aria-label={title}>
      <h3 className="tl-ctx-head">
        {title} <span className="num tl-ctx-count">{rows.length}</span>
      </h3>
      {note && rows.length > 0 && <p className="tl-ctx-note">{note}</p>}
      {rows.length === 0 ? (
        <p className="tl-ctx-none">{empty}</p>
      ) : (
        <div className="tl-ctx-rows">
          {rows.map((it) => (
            <ContextRow key={it.id} code={code} item={it} dimension={dimension} selected={selected === it.id} linked={linked.has(it.id)}
              onSelect={onSelect} menu={menu} />
          ))}
        </div>
      )}
    </section>
  );
}

export function ContextRow({
  code,
  item,
  dimension,
  selected,
  linked,
  onSelect,
  menu,
}: {
  code: string;
  item: TimelineItem;
  dimension: Dimension;
  selected: boolean;
  linked: boolean;
  onSelect: (id: string) => void;
  menu?: TimelineMenu;
}) {
  const tags = itemTags(item, dimension);
  const describes = describesText(item);
  // The row holds links, so the menu sits on a box-less wrapper around it (never inside the row's button).
  return (
    <div style={{ display: "contents" }} {...menu?.bind(item.id)}>
      <ListRow
        withLinks
        selected={selected}
        data-item={item.id}
        className={`tl-row${item.type === "account" ? " tl-row--account" : ""}${linked ? " tl-row--linked" : ""}`}
        title={item.label}
        secondary={
          <>
            <RefLink to={chronologyEventUrl(code, item.event_id)} title="Open the event in the chronology">
              <span className="num tl-row-date">{item.date_label || "Undated"}</span>
            </RefLink>
            {[...tags, describes, linked ? "linked to the selection" : null]
              .filter((t) => t && t !== "undated")
              .map((t) => ` · ${t}`)
              .join("")}
          </>
        }
        onClick={() => onSelect(item.id)}
      />
    </div>
  );
}
