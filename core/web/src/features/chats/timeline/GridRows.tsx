import { EyeInvisibleOutlined, FieldTimeOutlined, LockOutlined, ScissorOutlined } from "@caseorg/ui/icons";
import { Button, Tooltip } from "antd";
import { memo, type MouseEvent } from "react";
import { ContextMenu, type ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MarkedText } from "../../ai/MarkedText";
import type { SeqMarks } from "../notes/api";
import { NoteMarks, senderTitle } from "../notes/messageMenu";
import { KindMarkers, localFull, TZ_LABEL, utc } from "../format";
import { languageWords, transcriptLabel } from "../transcripts/words";
import { translationWords } from "./layerChoice";
import { clock, type Band, type Cell, type Row, type ScopeRow } from "./rows";
import type { MessageSection, TimelineMessage } from "./types";
import { shownTranslation, STALE_WORDS, type TimelineTranscript } from "./voiceNotes";
import "../transcripts/transcripts.css";
import "../translations/translations.css";

type R = Row<TimelineMessage>;

/** Per-message extras from the page: note markers, the selected run, the context menu. */
export interface MessageExtras {
  links?: (m: TimelineMessage) => React.ReactNode;
  marks: (m: TimelineMessage) => SeqMarks | undefined;
  ranged: (m: TimelineMessage) => boolean;
  /** In the time slice being chosen (across all columns). */
  sliced?: (m: TimelineMessage) => boolean;
  menu: (m: TimelineMessage) => ContextMenuItem[];
  /** The address of a message in its own chat. */
  original?: (m: TimelineMessage) => string | undefined;
  /** The sender's colour, as in the single-chat view. */
  colour?: (m: TimelineMessage) => string | undefined;
  /** Open (true) or fold (false) a private import's Confidential / Ignored section. */
  onSection?: (s: MessageSection, open: boolean) => void;
  /** Open (true) or fold (false) an out-of-scope stretch of the case scope. */
  onFold?: (key: string, open: boolean) => void;
  /** Right-click menu of a row's time (the time column): set the case scope there. */
  gutterMenu?: (row: { first: number; last: number }) => ContextMenuItem[];
}

const SECTION_WORDS = { confidential: "Confidential", ignore: "Ignored" } as const;

/** Icon and word for a section's status, never colour alone. */
function SectionMark({ s }: { s: MessageSection }) {
  return (
    <span className="ctl-section-status">
      {s.status === "confidential" ? <LockOutlined /> : <EyeInvisibleOutlined />} {SECTION_WORDS[s.status]}
    </span>
  );
}

/** The section's name without its status word ("Confidential · 1 Aug 2024 11:13" -> "1 Aug 2024 11:13"). */
function plainName(s: MessageSection) {
  const word = `${SECTION_WORDS[s.status]} · `;
  return s.label.startsWith(word) ? s.label.slice(word.length) : s.label;
}

/** A folded section: one bar in its chat's column, at the time of its first message. */
function SectionBar({ m, extras }: { m: TimelineMessage; extras?: MessageExtras }) {
  const s = m.section!;
  return (
    <div role="listitem" className="ctl-section-bar" data-msg={m.id} data-status={s.status}>
      <SectionMark s={s} />
      <span className="ctl-section-name">{plainName(s)}</span>
      <span className="muted chat-small">{s.total > s.count ? `${s.count} of ${s.total} messages` : `${s.count} ${s.count === 1 ? "message" : "messages"}`}</span>
      {extras?.onSection && (
        <Button size="small" type="link" aria-label={`Show the messages of ${s.label}`}
          onClick={(e) => { e.stopPropagation(); extras.onSection!(s, true); }}>Show</Button>
      )}
    </div>
  );
}

/** Messages that are a second copy of one in an earlier column: shown collapsed until opened. */
export interface Duplicates {
  /** Column titles by col, to name the chat that has the first copy. */
  titles: string[];
  /** Ids of the copies opened by the reader. */
  opened: ReadonlySet<string>;
  onToggle: (id: string) => void;
}

/** "Also in <chat> message N": where the first copy of a repeated message is. */
export function alsoIn(d: { col: number; seq: number }, titles: string[]) {
  return `Also in ${titles[d.col] ?? `chat ${d.col + 1}`} message ${d.seq}`;
}

/** The pattern of an empty cell: dotted rail (no messages) or hatching (outside the export). */
export function bandClass(b: Band | null | undefined) {
  if (!b) return "";
  return b.kind === "outside" ? " ctl-outside" : " ctl-none";
}

/** An out-of-scope stretch of the case scope across every column: folded (Show) or opened (Fold). */
function ScopeBar({ row, extras }: { row: ScopeRow; extras?: MessageExtras }) {
  const f = row.fold;
  return (
    <div className={`ctl-grid ctl-divider ctl-divider-scope${f.open ? " is-open" : ""}`} role="separator"
      aria-label={row.label} data-fold={f.key} data-status={f.status}>
      <span className="ctl-gutter" style={{ gridArea: "1 / 1" }} />
      <span className="ctl-divider-label" style={{ gridArea: "1 / 2 / 2 / -1" }}>
        <span className="ctl-divider-text">
          <ScissorOutlined aria-hidden /> <span className="ctl-scope-word">Out of scope</span> {row.label}
          {f.open && <span className="muted"> · shown below</span>}
          {extras?.onFold && (
            <Button size="small" type="link" aria-label={`${f.open ? "Fold" : "Show"} ${row.label}`}
              onClick={() => extras.onFold!(f.key, !f.open)}>{f.open ? "Fold" : "Show"}</Button>
          )}
        </span>
      </span>
    </div>
  );
}

/** One virtual row: a day divider, a silence divider, an out-of-scope stretch, or a row of cells. */
export const GridRow = memo(function GridRow({
  row,
  tz,
  selected,
  focusId,
  onSelect,
  extras,
  duplicates,
}: {
  row: R;
  tz: string;
  selected?: string;
  focusId?: string;
  onSelect: (m: TimelineMessage, e?: MouseEvent) => void;
  extras?: MessageExtras;
  duplicates?: Duplicates;
}) {
  if (row.kind === "scope") return <ScopeBar row={row} extras={extras} />;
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
              <FieldTimeOutlined aria-hidden />
            )}
            {row.label}
          </span>
        </span>
      </div>
    );
  }
  const time = (
    <span className="ctl-gutter num" title="Drag up or down in this column to choose a time slice. Right-click to set the case scope here.">
      {row.time}
      {row.same && (
        <span className="ctl-same" title={`Messages in this row are in the same ${row.same}; their order between chats is not known`}>
          <span aria-hidden>≈</span> same {row.same}
        </span>
      )}
    </span>
  );
  return (
    <div className="ctl-grid ctl-row">
      {extras?.gutterMenu ? (
        <ContextMenu className="ctl-gutter-menu" label={`Case scope at ${row.time || "this row"}`} items={() => extras.gutterMenu!(row)}>{time}</ContextMenu>
      ) : time}
      {row.cells.map((cell, c) => (
        <CellView key={c} time={row.time} cell={cell} tz={tz} selected={selected} focusId={focusId} onSelect={onSelect} extras={extras} duplicates={duplicates} />
      ))}
    </div>
  );
});

function CellView({
  time,
  cell,
  tz,
  selected,
  focusId,
  onSelect,
  extras,
  duplicates,
}: {
  /** The row's time in the time column. */
  time: string;
  cell: Cell<TimelineMessage>;
  tz: string;
  selected?: string;
  focusId?: string;
  onSelect: (m: TimelineMessage, e?: MouseEvent) => void;
  extras?: MessageExtras;
  duplicates?: Duplicates;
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
        <MessageItem key={m.id} rowTime={time} m={m} tz={tz} selected={m.id === selected} focusable={m.id === focusId} onSelect={onSelect} extras={extras} duplicates={duplicates} />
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

/**
 * Under a message that sent a voice note, in a column that shows a translation: the checked transcript, labelled as in
 * the chat itself ("Transcript · <model> · checked"), and the layer's translation of it ("Translation · Local AI · To
 * review"). Its own block under the message, never the message's text. Reviewing is done in the chat.
 */
function VoiceNote({ t, original }: { t: TimelineTranscript; original?: string }) {
  const translation = shownTranslation(t);
  return (
    <div className="chat-transcript ctl-voice">
      <p className="chat-transcript-label">
        {transcriptLabel(t)} <span className="muted">· {languageWords(t)}</span>
      </p>
      <span className="muted chat-small">Of {t.name}</span>
      <div className="chat-transcript-text" lang={t.language || undefined}>
        {t.text}
      </div>
      {translation && (
        <div className="chat-translation">
          <span className="chat-translation-label">{translationWords(translation)}</span>
          {translation.stale && <span className="muted chat-small"> · {STALE_WORDS}</span>}
          <div className="chat-translation-text" lang={translation.target_language}>
            <MarkedText text={translation.text} to={original} />
          </div>
        </div>
      )}
    </div>
  );
}

function MessageItem({
  rowTime,
  m,
  tz,
  selected,
  focusable,
  onSelect,
  extras,
  duplicates,
}: {
  rowTime: string;
  m: TimelineMessage;
  tz: string;
  selected: boolean;
  focusable: boolean;
  onSelect: (m: TimelineMessage, e?: MouseEvent) => void;
  extras?: MessageExtras;
  duplicates?: Duplicates;
}) {
  if (m.kind === "section" && m.section) return <SectionBar m={m} extras={extras} />;
  // A second copy of a message in an earlier column: one line saying where the first is, until opened.
  const copy = m.duplicate_of;
  const collapsed = !!copy && !duplicates?.opened.has(m.id);
  const ranged = extras?.ranged(m) ?? false;
  const sliced = extras?.sliced?.(m) ?? false;
  const at = Date.parse(m.at);
  const flagged = m.tz_status !== "ok";
  const own = Number.isNaN(at) ? m.sent_raw : clock(at, tz, m.precision === "second");
  const shifted = m.at !== m.sent_at && Date.parse(m.at) !== Date.parse(m.sent_at);
  const item = (
    <div
      role="listitem"
      className={`ctl-msg chat-kind-${m.kind}${m.section ? " ctl-msg-in-section" : ""}${m.fold ? " ctl-msg-out-of-scope" : ""}${ranged ? " chat-in-range" : ""}${sliced ? " chat-in-slice" : ""}${collapsed ? " ctl-msg-copy" : ""}`}
      data-msg={m.id}
      data-status={m.section?.status}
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
      <Tooltip placement="top" mouseEnterDelay={0.4} title={<div className="chat-tip">
              <div>Device time: {localFull(m.sent_local) ?? "not read"}</div>
              <div>UTC: {utc(m.at)}</div>
              {shifted && <div>UTC before clock correction: {utc(m.sent_at)}</div>}
              <div>As written: “{m.sent_raw}”</div>
              {flagged && <div>{TZ_LABEL[m.tz_status]}</div>}
            </div>}>
        <div className="chat-head">
          <span className="chat-sender" title={senderTitle(m)}>
            {m.name || m.sender || <span className="muted">{m.kind === "system" ? "System" : "No sender"}</span>}
          </span>
          {/* The time column says it already, unless the message has seconds or shares its row by hour or day. */}
          {(own !== rowTime || flagged) && <span className="chat-time num">
            {own}
            {flagged && <span className="dot m-warn chat-time-flag" role="img" aria-label={TZ_LABEL[m.tz_status]} />}
          </span>}
          <KindMarkers m={m} part="state" />
        </div>
      </Tooltip>
      {m.section && (
        <div className="ctl-section-tag">
          <SectionMark s={m.section} />
          <span className="ctl-section-name">{plainName(m.section)}</span>
          {extras?.onSection && (
            <Button size="small" type="link" aria-label={`Fold ${m.section.label}`}
              onClick={(e) => { e.stopPropagation(); extras.onSection!(m.section!, false); }}>Fold</Button>
          )}
        </div>
      )}
      {m.conflict && <strong>Matching Teams ID with different conversation or message details</strong>}
      {copy && (
        <div className="ctl-copy">
          <span>{alsoIn(copy, duplicates?.titles ?? [])}</span>
          {duplicates && (
            <Button
              type="link"
              size="small"
              className="ctl-copy-toggle"
              aria-expanded={!collapsed}
              aria-label={`${collapsed ? "Show" : "Hide"} this copy of message ${m.seq}`}
              onClick={(e) => {
                e.stopPropagation();
                duplicates.onToggle(m.id);
              }}
              onKeyDown={(e) => e.stopPropagation()}
            >
              {collapsed ? "Show" : "Hide"}
            </Button>
          )}
        </div>
      )}
      {!collapsed && (
        <div className="chat-bubble" data-colour={m.kind !== "system" ? extras?.colour?.(m) : undefined}>
        {m.body && <div className="chat-text">{m.body}</div>}
        {m.translation && (
          <div className="chat-translation">
            <span className="chat-translation-label" title={m.translation.note || undefined}>
              {translationWords(m.translation)}
            </span>
            {m.translation.status === "rejected" ? (
              <span className="muted chat-small"> (not shown)</span>
            ) : (
              <div className="chat-translation-text" lang={m.translation.target_language}>
                <MarkedText text={m.translation.text} to={extras?.original?.(m)} />
              </div>
            )}
          </div>
        )}
        <KindMarkers m={m} part="content" />
        {m.transcripts?.map((t) => <VoiceNote key={t.id} t={t} original={extras?.original?.(m)} />)}
        </div>
      )}
      <NoteMarks marks={extras?.marks(m)} />
      {extras?.links?.(m)}
      {ranged && <span className="chat-sr">In the selected run of messages</span>}
      {sliced && <span className="chat-sr">In the time slice</span>}
    </div>
  );
  if (!extras) return item;
  return (
    <ContextMenu className="chat-msg-menu" label={`Actions for message ${m.seq}`} items={() => extras.menu(m)}>
      {item}
    </ContextMenu>
  );
}
