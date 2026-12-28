import { RefLink } from "@caseorg/ui/links/RefLink";
import { useNavigate } from "react-router-dom";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow } from "@caseorg/ui/shell/parts";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { useMenuKit } from "../../claims/menuKit";
import { itemItems } from "./storylineMenus";
import { storylineTags } from "./StorylineCanvas";
import type { StorylineItem, StorylineResponse } from "./types";

interface Props {
  code: string;
  data: StorylineResponse;
  byId: Map<string, StorylineItem>;
  selected?: string;
  linked: Set<string>;
  onSelect: (id: string) => void;
  /** This page with ?event= set to the item's event. */
  itemHref: (it: StorylineItem) => string;
  /** Called when a reference link is followed (shows the Event tab). */
  onFollow: () => void;
}

/** An event reference: a real link that selects the event on this page (same ?event= as the timeline). */
function ItemButton({
  id,
  byId,
  selected,
  itemHref,
  onFollow,
}: {
  id: string;
  byId: Props["byId"];
  selected?: string;
  itemHref: (it: StorylineItem) => string;
  onFollow: () => void;
}) {
  const it = byId.get(id);
  if (!it) return <span className="an-none">Not on this storyline</span>;
  return (
    <RefLink to={itemHref(it)} className={selected === id ? "sl-item-sel" : undefined} onClick={onFollow}>
      <span className="num sl-date">{dateText(it.date_label) || "Undated"}</span> {it.label}
    </RefLink>
  );
}

/** Under the line: the recorded links as a table (the overlay's accessible twin), changes over time, undated items. */
export function StorylineLists({ code, data, byId, selected, linked, onSelect, itemHref, onFollow }: Props) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const laneLabel = (id: string) => data.lanes.find((l) => l.id === id)?.label ?? id;
  return (
    <div className="sl-lists">
      {menu}
      <section className="sl-sec sl-sec--links" aria-label="Links">
        <h3 className="tl-ctx-head">
          Links <span className="num tl-ctx-count">{data.links.length}</span>
        </h3>
        <p className="tl-ctx-note">Recorded relations between items on this storyline.</p>
        {data.links.length === 0 ? (
          <p className="tl-ctx-none">No recorded relations between these items.</p>
        ) : (
          <div className="mp-table sl-table">
            <table aria-label="Links between items">
              <thead>
                <tr>
                  <th scope="col">From</th>
                  <th scope="col">Recorded relation</th>
                  <th scope="col">To</th>
                </tr>
              </thead>
              <tbody>
                {data.links.map((l) => {
                  const touches = !!selected && (l.from === selected || l.to === selected);
                  return (
                    <tr key={l.id} className={touches ? "mp-sel" : undefined}>
                      <td>
                        <ItemButton id={l.from} byId={byId} selected={selected} itemHref={itemHref} onFollow={onFollow} />
                      </td>
                      <td>
                        {l.label}
                        {touches && <div className="cl-meta">Touches the selection</div>}
                      </td>
                      <td>
                        <ItemButton id={l.to} byId={byId} selected={selected} itemHref={itemHref} onFollow={onFollow} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="sl-sec" aria-label="Changes over time">
        <h3 className="tl-ctx-head">
          Changes over time <span className="num tl-ctx-count">{data.changes.length}</span>
        </h3>
        {data.changes.length === 0 ? (
          <p className="tl-ctx-none">No recorded changes for this focus.</p>
        ) : (
          <ol className="sl-changes">
            {data.changes.map((c, i) => (
              <li key={i}>
                <span className="num sl-date">{dateText(c.date_label) || "Undated"}</span>
                <span>{c.text}</span>
              </li>
            ))}
          </ol>
        )}
      </section>

      <section className="sl-sec" aria-label="Undated">
        <h3 className="tl-ctx-head">
          Undated <span className="num tl-ctx-count">{data.undated.length}</span>
        </h3>
        {data.undated.length > 0 && <p className="tl-ctx-note">No date is recorded, so these have no place on the line.</p>}
        {data.undated.length === 0 ? (
          <p className="tl-ctx-none">No undated items.</p>
        ) : (
          <div className="sl-undated">
            {data.undated.map((it) => (
              <ListRow
                key={`${it.id}@${it.lane}`}
                data-item={it.id}
                selected={selected === it.id}
                className={`tl-row${linked.has(it.id) ? " tl-row--linked" : ""}`}
                title={it.label}
                secondary={[...new Set([laneLabel(it.lane), ...storylineTags(it), linked.has(it.id) ? "linked to the selection" : ""])]
                  .filter(Boolean)
                  .join(" · ")}
                onClick={() => onSelect(it.id)}
                {...bind(() =>
                  itemItems(kit, code, it, { onSelect: () => onSelect(it.id), href: itemHref(it), go: navigate }),
                )}
              />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
