import { Select, Tooltip } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl } from "@caseorg/ui/links/urls";
import { PlatformMark, plural } from "../format";
import type { TimelineColumn } from "./types";

/** A clock offset in words: "+1 h 5 m", "−30 s", "none". */
export function offsetLabel(sec: number) {
  if (!sec) return "none";
  const sign = sec < 0 ? "−" : "+";
  let s = Math.abs(sec);
  const parts: string[] = [];
  const d = Math.floor(s / 86400);
  s %= 86400;
  const h = Math.floor(s / 3600);
  s %= 3600;
  const m = Math.floor(s / 60);
  s %= 60;
  if (d) parts.push(`${d} d`);
  if (h) parts.push(`${h} h`);
  if (m) parts.push(`${m} m`);
  if (s) parts.push(`${s} s`);
  return `${sign}${parts.join(" ")}`;
}

const PRECISION: Record<string, string> = {
  minute: "to the minute",
  second: "to the second",
  mixed: "mixed precision",
};

/** A short name for a zone: its city ("Vancouver"), or the zone itself ("UTC"). */
export function shortZone(zone: string) {
  const city = zone.split("/").pop() ?? zone;
  return city.replace(/_/g, " ");
}

/** Column headers above the grid, one per chat, after the time gutter. */
export function ColumnHeaders({
  code,
  columns,
  zone,
  onLayer,
}: {
  code: string;
  columns: TimelineColumn[];
  zone: string;
  /** Choose the translation layer shown under a chat's messages (null = none). */
  onLayer?: (label: string, layer: number | null) => void;
}) {
  return (
    <div className="ctl-grid ctl-head-row">
      <Tooltip title={`Times in this column are in ${zone}`} placement="bottomLeft">
        <span className="ctl-gutter ctl-head-gutter" aria-label={`Times in ${zone}`}>
          <span className="ctl-head-gutter-label">Times in</span>
          <span className="ctl-head-gutter-zone">{shortZone(zone)}</span>
        </span>
      </Tooltip>
      {columns.map((c) => (
        <div key={c.col} className="ctl-colhead" role="columnheader">
          <div className="ctl-colhead-title">
            <RefLink className="ctl-colhead-id" to={chatUrl(code, c.label, { v: c.version, gen: c.generation ?? undefined })} title="Open in single chat">
              <span className="id">{c.label}</span>
            </RefLink>
            <span className="ctl-colhead-name" title={c.title}>
              {c.title || c.label}
            </span>
          </div>
          <div className="ctl-colhead-meta">
            <PlatformMark platform={c.platform} label={c.platform_label} />
            <span title="The exporting device's clock">
              {c.timezone}
              {!c.timezone_confirmed && (
                <span className="chat-status">
                  {" "}
                  <span className="dot m-warn" aria-hidden /> timezone assumed
                </span>
              )}
            </span>
            {c.offset_seconds !== 0 && (
              <span className="chat-status" title="This chat's times are shifted by a clock correction">
                <span className="dot m-warn" aria-hidden /> clock {offsetLabel(c.offset_seconds)}
              </span>
            )}
            {c.precision && <span>{PRECISION[c.precision] ?? c.precision}</span>}
            {c.generation == null && (
              <span className="chat-status">
                <span className="dot m-pending" aria-hidden /> not read yet
              </span>
            )}
            {c.untimed_count > 0 && (
              <span className="chat-status" title="Messages without a readable time are not in this view">
                <span className="dot m-warn" aria-hidden /> {plural(c.untimed_count, "message")} without a time
              </span>
            )}
          </div>
          {onLayer && (c.translation_layers?.length || c.translation) ? (
            <div className="ctl-colhead-layer">
              <Select
                size="small"
                variant="borderless"
                popupMatchSelectWidth={false}
                aria-label={`Translation shown under the messages of ${c.title || c.label}`}
                value={c.translation?.id ?? 0}
                onChange={(id) => onLayer(c.label, id || null)}
                options={[
                  { value: 0, label: "No translation" },
                  ...layerOptions(c).map((x) => ({ value: x.id, label: `Translation · ${x.target_language} · ${x.method_label}` })),
                ]}
              />
            </div>
          ) : null}
        </div>
      ))}
    </div>
  );
}

/** The layers a column offers, with the one shown first added when it is no longer offered (put away). */
function layerOptions(c: TimelineColumn) {
  const offered = c.translation_layers ?? [];
  return c.translation && !offered.some((x) => x.id === c.translation!.id) ? [c.translation, ...offered] : offered;
}
