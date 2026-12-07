import { Tooltip } from "antd";
import { memo, type MouseEvent } from "react";
import { ContextMenu, type ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import type { SeqMarks } from "../notes/api";
import { NoteMarks } from "../notes/messageMenu";
import { KindMarkers, localFull, TZ_LABEL, utc } from "../format";
import { clock, type Band, type Cell, type Row } from "./rows";
import type { TimelineMessage } from "./types";

type R = Row<TimelineMessage>;

/** Per-message extras from the page: note markers, the selected run, the context menu. */
export interface MessageExtras {
  marks: (m: TimelineMessage) => SeqMarks | undefined;
  ranged: (m: TimelineMessage) => boolean;
  menu: (m: TimelineMessage) => ContextMenuItem[];
}

/** The pattern of an empty cell: dotted rail (no messages) or hatching (outside the export). */
export function bandClass(b: Band | null | undefined) {
  if (!b) return "";
  return b.kind === "outside" ? " ctl-outside" : " ctl-none";
}

/** One virtual row: a day divider, a silence divider, or a row of cells. */
export const GridRow = memo(function GridRow({
  row,
  tz,
  selected,
  focusId,
  onSelect,
  extras,
}: {
  row: R;
  tz: string;
  selected?: string;
  focusId?: string;
  onSelect: (m: TimelineMessage, e?: MouseEvent) => void;
  extras?: MessageExtras;
}) {
  if (row.kind !== "msgs") {
    // Dividers keep each column's empty-band pattern so rails and hatching run through them.
    return (
      <div className={`ctl-grid ctl-divider ctl-divider-${row.kind}`} role="separator" aria-label={row.label}>
        <span className="ctl-gutter" style={{ gridArea: "1 / 1" }} />
        {row.bands.map((b, c) => (
          <span key={c} className={`ctl-cell${bandClass(b)}`} style={{ gridArea: `1 / ${c + 2}` }} />
        ))}
        {/* Over the cells; the words stick to the left edge of the view when scrolled sideways. */}
        <span className="ctl-divider-label" style={{ gridArea: "1 / 2 / 2 / -1" }}>
          <span className="ctl-divider-text">
            {row.kind === "silence" && (
              <span className="ctl-silence-mark" aria-hidden>
                ⋯{" "}
              </span>
            )}
            {row.label}
          </span>
        </span>
      </div>
    );
  }
  return (
    <div className="ctl-grid ctl-row">
      <span className="ctl-gutter num">
        {row.time}
        {row.same && (
          <span className="ctl-same" title={`Messages in this row are in the same ${row.same}; their order between chats is not known`}>
            <span aria-hidden>≈</span> same {row.same}
          </span>
        )}
      </span>
      {row.cells.map((cell, c) => (
        <CellView key={c} cell={cell} tz={tz} selected={selected} focusId={focusId} onSelect={onSelect} extras={extras} />
      ))}
    </div>
  );
});

function CellView({
  cell,
  tz,
  selected,
  focusId,
  onSelect,
  extras,
}: {
  cell: Cell<TimelineMessage>;
  tz: string;
  selected?: string;
  focusId?: string;
  onSelect: (m: TimelineMessage, e?: MouseEvent) => void;
  extras?: MessageExtras;
}) {
  if (cell.kind !== "msgs") {
    return (
      <div className={`ctl-cell${bandClass(cell.band)}`}>
        {cell.first && <BandLabel band={cell.band} />}
      </div>
    );
  }
  return (
    <div className="ctl-cell ctl-cell-msgs" role="list">
      {cell.messages.map((m) => (
        <MessageItem key={m.id} m={m} tz={tz} selected={m.id === selected} focusable={m.id === focusId} onSelect={onSelect} extras={extras} />
      ))}
    </div>
  );
}

/** The words of an empty band, with its pattern as a small swatch (never colour alone). */
export function BandLabel({ band, pinned }: { band: Band; pinned?: boolean }) {
  return (
    <span className={`ctl-band-label${band.kind === "outside" ? " is-outside" : ""}${pinned ? " is-pinned" : ""}`}>
      <span className="ctl-swatch" aria-hidden />
      {band.label}
    </span>
  );
}

function MessageItem({
  m,
  tz,
  selected,
  focusable,
  onSelect,
  extras,
}: {
  m: TimelineMessage;
  tz: string;
  selected: boolean;
  focusable: boolean;
  onSelect: (m: TimelineMessage, e?: MouseEvent) => void;
  extras?: MessageExtras;
}) {
  const ranged = extras?.ranged(m) ?? false;
  const at = Date.parse(m.at);
  const flagged = m.tz_status !== "ok";
  const shifted = m.at !== m.sent_at && Date.parse(m.at) !== Date.parse(m.sent_at);
  const item = (
    <div
      role="listitem"
      className={`ctl-msg chat-kind-${m.kind}${ranged ? " chat-in-range" : ""}`}
      data-msg={m.id}
      aria-current={selected ? "true" : undefined}
      tabIndex={focusable ? 0 : -1}
      onClick={(e) => onSelect(m, e)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onSelect(m);
        }
      }}
    >
      <div className="ctl-msg-head">
        <Tooltip
          placement="top"
          mouseEnterDelay={0.4}
          title={
            <div className="chat-tip">
              <div>Device time: {localFull(m.sent_local) ?? "not read"}</div>
              <div>UTC: {utc(m.at)}</div>
              {shifted && <div>UTC before clock correction: {utc(m.sent_at)}</div>}
              <div>As written: “{m.sent_raw}”</div>
              {flagged && <div>{TZ_LABEL[m.tz_status]}</div>}
            </div>
          }
        >
          <span className="chat-time num">
            {Number.isNaN(at) ? m.sent_raw : clock(at, tz, m.precision === "second")}
            {flagged && <span className="dot m-warn chat-time-flag" role="img" aria-label={TZ_LABEL[m.tz_status]} />}
          </span>
        </Tooltip>
        <span className="chat-sender" title={m.sender}>
          {m.sender || <span className="muted">{m.kind === "system" ? "System" : "No sender"}</span>}
        </span>
      </div>
      {m.body && <div className="chat-text">{m.body}</div>}
      <KindMarkers m={m} />
      <NoteMarks marks={extras?.marks(m)} />
      {ranged && <span className="chat-sr">In the selected run of messages</span>}
    </div>
  );
  if (!extras) return item;
  return (
    <ContextMenu className="chat-msg-menu" label={`Actions for message ${m.seq}`} items={() => extras.menu(m)}>
      {item}
    </ContextMenu>
  );
}
