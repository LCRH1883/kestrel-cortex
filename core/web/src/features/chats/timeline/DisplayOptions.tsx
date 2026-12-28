import { Input, InputNumber, Select } from "antd";
import { useEffect, useState } from "react";
import { validZone } from "./rows";
import type { Grouping } from "./types";

export const GROUPINGS: { value: Grouping; label: string }[] = [
  { value: "minute", label: "Same minute shares a row" },
  { value: "strict", label: "One message per row" },
  { value: "hour", label: "Same hour shares a row" },
  { value: "day", label: "Same day shares a row" },
];

/** What Display offers: grouping, pause threshold and display timezone. */
export function DisplayOptions({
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
  );
}
