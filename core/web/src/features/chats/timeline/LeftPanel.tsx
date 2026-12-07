import { ArrowDownOutlined, ArrowUpOutlined } from "@ant-design/icons";
import { Alert, Button, Checkbox, Input, InputNumber, Select, Spin, Tooltip } from "antd";
import { useEffect, useState } from "react";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { PlatformMark, plural, StatusMark } from "../format";
import type { ChatSourceSummary } from "../types";
import { validZone } from "./rows";
import type { Grouping } from "./types";

export const MAX_COLUMNS = 8;

/** Chats that have been read can be shown; ones still waiting or failed cannot. */
export const showable = (s: ChatSourceSummary) => s.status === "ready" || s.status === "needs_review";

/** Left panel: which chats are columns, and in which order. */
export function ChatPicker({
  sources,
  loading,
  error,
  chosen,
  onChange,
}: {
  sources: ChatSourceSummary[];
  loading: boolean;
  error?: string;
  chosen: string[];
  onChange: (labels: string[]) => void;
}) {
  const byLabel = new Map(sources.map((s) => [s.label, s]));
  const full = chosen.length >= MAX_COLUMNS;
  const move = (i: number, d: number) => {
    const next = [...chosen];
    [next[i], next[i + d]] = [next[i + d], next[i]];
    onChange(next);
  };
  const others = sources.filter((s) => !chosen.includes(s.label));
  return (
    <>
      <PanelSection title="Columns" count={chosen.length}>
        {!chosen.length && <p className="muted chat-side-pad">Tick chats below to put them side by side (up to {MAX_COLUMNS}).</p>}
        <ol className="ctl-chosen" aria-label="Chats shown, in column order">
          {chosen.map((label, i) => {
            const s = byLabel.get(label);
            return (
              <li key={label}>
                <Checkbox checked onChange={() => onChange(chosen.filter((l) => l !== label))} aria-label={`Remove ${label}`} />
                <Tooltip title={s?.title || label} placement="right" mouseEnterDelay={0.5}>
                  <span className="ctl-chosen-text">
                    <span className="ctl-chosen-name">
                      <span className="num muted">{i + 1}.</span> {s?.title || label}
                    </span>
                    <span className="id ctl-chosen-label">{label}</span>
                  </span>
                </Tooltip>
                <span className="ctl-chosen-move">
                  <Button size="small" type="text" icon={<ArrowUpOutlined />} disabled={i === 0} onClick={() => move(i, -1)} aria-label={`Move ${label} left`} title="Move left" />
                  <Button
                    size="small"
                    type="text"
                    icon={<ArrowDownOutlined />}
                    disabled={i === chosen.length - 1}
                    onClick={() => move(i, 1)}
                    aria-label={`Move ${label} right`}
                    title="Move right"
                  />
                </span>
              </li>
            );
          })}
        </ol>
      </PanelSection>
      <PanelSection title="Other chats" count={others.length} defaultOpen>
        {error && <Alert type="error" showIcon title={error} style={{ margin: "0 12px" }} />}
        {loading && <Spin size="small" style={{ display: "block", margin: 16 }} />}
        {full && <p className="muted chat-side-pad">{MAX_COLUMNS} columns is the most; remove one to add another.</p>}
        <ul className="ctl-others">
          {others.map((s) => (
            <li key={s.label}>
              <Checkbox
                disabled={full || !showable(s)}
                checked={false}
                onChange={() => onChange([...chosen, s.label])}
                aria-label={`Add ${s.title || s.label}`}
              >
                <span className="ctl-other-name">{s.title || s.label}</span>
              </Checkbox>
              <span className="chat-source-meta">
                <span className="id">{s.label}</span>
                <PlatformMark platform={s.platform} label={s.platform_label} />
                <span className="num">{plural(s.message_count, "message")}</span>
                {s.status !== "ready" && <StatusMark status={s.status} label={s.status_label} />}
              </span>
            </li>
          ))}
        </ul>
      </PanelSection>
    </>
  );
}

const GROUPINGS: { value: Grouping; label: string }[] = [
  { value: "minute", label: "Same minute shares a row" },
  { value: "strict", label: "One message per row" },
  { value: "hour", label: "Same hour shares a row" },
  { value: "day", label: "Same day shares a row" },
];

/** Left panel: grouping, pause threshold and display timezone. */
export function OptionsSection({
  grouping,
  gapMinutes,
  tz,
  browserZone,
  onChange,
}: {
  grouping: Grouping;
  gapMinutes: number;
  /** "" = browser zone. */
  tz: string;
  browserZone: string;
  onChange: (patch: { group?: Grouping; gap?: number; tz?: string }) => void;
}) {
  const mode = tz === "" ? "browser" : tz === "UTC" ? "UTC" : "other";
  const [zone, setZone] = useState(mode === "other" ? tz : "");
  const [other, setOther] = useState(mode === "other");
  useEffect(() => {
    setOther(mode === "other");
    if (mode === "other") setZone(tz);
  }, [tz, mode]);
  const zoneOk = validZone(zone);
  return (
    <PanelSection title="Options">
      <div className="chat-form ctl-options">
        <label htmlFor="ctl-group">Rows</label>
        <Select id="ctl-group" value={grouping} options={GROUPINGS} onChange={(v) => onChange({ group: v })} />
        <label htmlFor="ctl-gap">Mark a pause in every chat longer than</label>
        <span className="ctl-inline">
          <InputNumber
            id="ctl-gap"
            min={1}
            max={720}
            step={1}
            value={Math.round((gapMinutes / 60) * 10) / 10}
            onChange={(v) => v != null && onChange({ gap: Math.min(43200, Math.max(10, Math.round(Number(v) * 60))) })}
            style={{ width: 90 }}
          />
          <span>hours</span>
        </span>
        <label htmlFor="ctl-tz">Show times in</label>
        <Select
          id="ctl-tz"
          value={other ? "other" : mode}
          onChange={(v) => {
            if (v === "other") setOther(true);
            else onChange({ tz: v === "browser" ? "" : "UTC" });
          }}
          options={[
            { value: "browser", label: `This computer (${browserZone})` },
            { value: "UTC", label: "UTC" },
            { value: "other", label: "Another timezone…" },
          ]}
        />
        {other && (
          <>
            <Input.Search
              aria-label="Timezone name, e.g. America/Toronto"
              placeholder="e.g. America/Toronto"
              value={zone}
              status={zone && !zoneOk ? "error" : undefined}
              enterButton="Use"
              onChange={(e) => setZone(e.target.value)}
              onSearch={(v) => validZone(v.trim()) && onChange({ tz: v.trim() })}
            />
            {zone && !zoneOk && <p className="muted chat-small">Not a timezone name this browser knows.</p>}
          </>
        )}
      </div>
    </PanelSection>
  );
}
