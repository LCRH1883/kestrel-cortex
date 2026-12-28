import { MessageOutlined } from "@caseorg/ui/icons";
import { useNavigate } from "react-router-dom";
import { Alert, Button, Input, InputNumber, Spin } from "antd";
import { useState, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { Prop, PropertyList, PanelSection } from "@caseorg/ui/shell/parts";
import { DIRECTION_LABEL, KindMarkers, localFull, PRECISION_LABEL, TZ_LABEL, utc } from "../format";
import { MessageLead, OriginalView } from "../MessagePanel";
import { errorText, useClock, useSetClock } from "./api";
import { importName, reviewIdOf, reviewMessageUrl } from "../privateColumns";
import { offsetLabel } from "./Columns";
import { clock, dayLabel } from "./rows";
import type { TimelineColumn, TimelineMessage } from "./types";

/** Right panel: the selected message. */
export function TimelineSide({
  code,
  message,
  column,
  tz,
  selected,
  notes,
  originalSignal,
}: {
  code: string;
  message?: TimelineMessage;
  column?: TimelineColumn;
  tz: string;
  selected?: string;
  /** The notes and evidence section for the message. */
  notes?: (m: TimelineMessage) => ReactNode;
  /** "Show in original" from a message's menu. */
  originalSignal?: { seq: number; col: number; n: number };
}) {
  const navigate = useNavigate();
  if (!message || !column)
    return (
      <p className="muted chat-side-pad">
        {selected ? "The selected message is not loaded. Scroll or jump to it." : "Select a message to see its times and where it came from."}
      </p>
    );
  const m = message;
  const at = Date.parse(m.at);
  const ref = { code, label: column.label, v: column.version, gen: column.generation ?? undefined };
  const review = reviewIdOf(column.label);
  return (
    <>
      <MessageLead number={m.seq} from={importName(column.title || column.label)} body={m.body}>
        {review != null ? (
          <Button size="small" icon={<MessageOutlined />} onClick={() => navigate(reviewMessageUrl(code, review, m.seq))} title="This message in its private import">
            Open in private import
          </Button>
        ) : (
          <Button size="small" icon={<MessageOutlined />} title="This message in its own chat"
            onClick={() => navigate(chatUrl(code, column.label, { v: column.version, gen: column.generation ?? undefined, msg: m.seq }))}>
            Open in single chat
          </Button>
        )}
      </MessageLead>
      <PanelSection title="Who and when">
        <PropertyList labelWidth={104}>
          <Prop label="From">
            {m.name || m.sender || <span className="muted">none</span>}
            {m.name && m.name !== m.sender && <div className="muted chat-small">Written in the export as “{m.sender}”</div>}
          </Prop>
          <Prop label="Shown as">
            <span className="num">
              {dayLabel(at, tz)} {clock(at, tz, m.precision === "second")}
            </span>
            <span className="muted"> ({tz})</span>
          </Prop>
          <Prop label="Phone time">
            {localFull(m.sent_local) ?? <span className="muted">not read</span>}
            <span className="muted">
              {" "}
              {review != null ? "(as written, no timezone)" : <>({column.timezone}
              {column.timezone_confirmed ? "" : ", assumed"})</>}
            </span>
          </Prop>
          <Prop label="World time">{utc(m.at)}</Prop>
          {column.offset_seconds !== 0 && (
            <Prop label="As read">
              {utc(m.sent_at)} <span className="muted">(before the clock correction of {offsetLabel(column.offset_seconds)})</span>
            </Prop>
          )}
          <Prop label="As written"><span className="mono">{m.sent_raw || "–"}</span></Prop>
          <Prop label="Precise to">{PRECISION_LABEL[m.precision] ?? m.precision}</Prop>
          {m.tz_status !== "ok" && (
            <Prop label="Clock change">
              <span className="chat-status">
                <span className="dot m-warn" aria-hidden /> {TZ_LABEL[m.tz_status] ?? m.tz_status}
              </span>
            </Prop>
          )}
          <Prop label="Direction">{DIRECTION_LABEL[m.direction] ?? m.direction}</Prop>
          {(m.kind !== "text" || m.media.length > 0 || m.edited) && <Prop label="Kind"><KindMarkers m={m} /></Prop>}
        </PropertyList>
      </PanelSection>
      <PanelSection title="Where it came from">
        <PropertyList labelWidth={104}>
          <Prop label="Chat">{importName(column.title)} <span className="muted">{column.platform_label}</span></Prop>
          {review == null && <Prop label="File"><RefLink className="id" to={evidenceUrl(code, column.label)}>{column.label}</RefLink></Prop>}
          {review == null && (
            <Prop label="Lines">
              <span className="num">{m.lines[0] === m.lines[1] ? m.lines[0] : `${m.lines[0]}–${m.lines[1]}`}</span>
            </Prop>
          )}
        </PropertyList>
        {review == null && (
          <OriginalView
            key={JSON.stringify([code, column.label, column.version, column.generation, m.seq])}
            chat={ref}
            lines={m.lines}
            openSignal={originalSignal?.seq === m.seq && originalSignal.col === m.col ? originalSignal.n : 0}
          />
        )}
      </PanelSection>
      {review == null && notes?.(m)}
    </>
  );
}

const LIMIT = 7 * 86400;

/** The chat's clock correction: current offset, its history, and setting a new one with a reason. */
export function ClockSection({ code, column }: { code: string; column: TimelineColumn }) {
  const state = useClock(code, column.label);
  const set = useSetClock(code, column.label);
  const [editing, setEditing] = useState(false);
  const [offset, setOffset] = useState<number | null>(column.offset_seconds);
  const [reason, setReason] = useState("");
  const current = state.data?.offset_seconds ?? column.offset_seconds;
  const valid = offset != null && Number.isInteger(offset) && Math.abs(offset) <= LIMIT && reason.trim().length > 0;

  return (
    <PanelSection title={`Clock of ${column.label}`}>
      <p className="muted chat-small chat-side-pad">
        Shifts every time in this chat, for example when the device clock was wrong. The export and its reading are not
        changed.
      </p>
      <PropertyList labelWidth={104}>
        <Prop label="Correction">
          <span className="num">{offsetLabel(current)}</span>
        </Prop>
      </PropertyList>
      {state.isPending && <Spin size="small" />}
      {state.isError && <Alert type="error" showIcon title={errorText(state.error)} />}
      {!!state.data?.history.length && (
        <ol className="ctl-clock-log" aria-label="Clock corrections, newest first">
          {state.data.history.map((h, i) => (
            <li key={i}>
              <span className="num">
                {offsetLabel(h.previous_offset_seconds)} → {offsetLabel(h.offset_seconds)}
              </span>
              <span className="muted chat-small">
                {" "}
                {utc(h.created_at)}
                {h.created_by ? ` · ${h.created_by}` : ""}
              </span>
              <div className="chat-small">{h.reason}</div>
            </li>
          ))}
        </ol>
      )}
      {!editing ? (
        <Button size="small" onClick={() => (setOffset(current), setEditing(true))}>
          Change the correction
        </Button>
      ) : (
        <div className="chat-form">
          <label htmlFor="ctl-offset">New correction, in seconds (+ moves later, − earlier)</label>
          <span className="ctl-inline">
            <InputNumber id="ctl-offset" min={-LIMIT} max={LIMIT} step={60} precision={0} value={offset} onChange={setOffset} style={{ width: 140 }} />
            <span className="muted">{offset != null ? offsetLabel(offset) : ""}</span>
          </span>
          <label htmlFor="ctl-reason">Reason (required, kept in the log)</label>
          <Input.TextArea id="ctl-reason" autoSize={{ minRows: 2, maxRows: 5 }} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} />
          {set.isError && <Alert type="error" showIcon title={errorText(set.error)} />}
          <span className="ctl-inline">
            <Button
              size="small"
              type="primary"
              disabled={!valid}
              loading={set.isPending}
              onClick={() =>
                set.mutate(
                  { offset_seconds: offset!, reason: reason.trim() },
                  { onSuccess: () => (setEditing(false), setReason("")) },
                )
              }
            >
              Save correction
            </Button>
            <Button size="small" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </span>
        </div>
      )}
    </PanelSection>
  );
}
