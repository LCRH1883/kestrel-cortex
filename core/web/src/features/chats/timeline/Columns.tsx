import { ArrowLeftOutlined, ArrowRightOutlined, CloseOutlined, FieldTimeOutlined, MessageOutlined, TeamOutlined } from "@caseorg/ui/icons";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl } from "@caseorg/ui/links/urls";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { importName, reviewIdOf, reviewMessageUrl } from "../privateColumns";
import { PlatformIcon, plural } from "../format";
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
export function ColumnHeaders({ code, columns, zone, onLayer, picked, onPick, onMove, onRemove }: {
  code: string;
  columns: TimelineColumn[];
  zone: string;
  /** The chat shown in the Chat tab; clicking a column's name picks it. */
  picked?: string;
  onPick?: (label: string) => void;
  /** Choose the translation layer shown under a chat's messages (null = none). */
  onLayer?: (label: string, layer: number | null) => void;
  onMove?: (label: string, by: number) => void;
  onRemove?: (label: string) => void;
}) {
  const navigate = useNavigate();
  return (
    <div className="ctl-grid ctl-head-row">
      <span className="ctl-gutter ctl-head-gutter" title={`Times are in ${zone}`} aria-label={`Times in ${zone}`}>Time</span>
      {columns.map((c, i) => {
        const review = reviewIdOf(c.label);
        const name = importName(c.title || c.label);
        const single = review != null ? reviewMessageUrl(code, review) : chatUrl(code, c.label, { v: c.version, gen: c.generation ?? undefined });
        const layers = onLayer && (c.translation_layers?.length || c.translation) ? layerOptions(c) : [];
        const about = [review != null ? "Private import, times as written" : `Times of ${c.timezone}`, c.precision && (PRECISION[c.precision] ?? c.precision)]
          .filter(Boolean).join(", ");
        return (
          <div key={c.col} className="ctl-colhead" role="columnheader" data-picked={picked === c.label || undefined}>
            <PlatformIcon platform={c.platform} />
            <div className="ctl-colhead-text">
              {onPick ? (
                <button type="button" className="ctl-colhead-name ctl-colhead-pick" title={`${name}: people, details and settings`}
                  aria-pressed={picked === c.label} onClick={() => onPick(c.label)}>{name}</button>
              ) : <span className="ctl-colhead-name" title={c.title}>{name}</span>}
              <div className="ctl-colhead-meta">
                <span title={about}>{c.platform_label}</span>
                {review == null && <RefLink className="id" to={single} title="Open in single chat">{c.label}</RefLink>}
                {review == null && !c.timezone_confirmed && (
                  <span className="chat-status" title={`Times read as ${c.timezone}; not confirmed`}><span className="dot m-warn" aria-hidden /> timezone assumed</span>
                )}
                {c.offset_seconds !== 0 && (
                  <span className="chat-status" title="This chat's times are shifted by a clock correction">
                    <span className="dot m-warn" aria-hidden /> clock {offsetLabel(c.offset_seconds)}
                  </span>
                )}
                {review == null && c.generation == null && (
                  <span className="chat-status"><span className="dot m-pending" aria-hidden /> not read yet</span>
                )}
                {c.untimed_count > 0 && (
                  <span className="chat-status" title="Messages without a readable time are not in this view">
                    <span className="dot m-warn" aria-hidden /> {plural(c.untimed_count, "message")} without a time
                  </span>
                )}
                {c.translation && <span>Translation · {c.translation.target_language} · {c.translation.method_label}</span>}
              </div>
            </div>
            <MoreMenu label={`Actions for ${name}`} selectedKeys={[`layer-${c.translation?.id ?? 0}`]} items={[
              { key: "single", label: review != null ? "Open the private import" : "Open in single chat", icon: <MessageOutlined />, onSelect: () => navigate(single) },
              ...(onPick ? [{ key: "details", label: "People, details and settings", icon: <TeamOutlined />, onSelect: () => onPick(c.label) },
                ...(review == null ? [{ key: "clock", label: "Fix the clock", icon: <FieldTimeOutlined />, onSelect: () => onPick(c.label) }] : [])] : []),
              ...(layers.length ? [
                { type: "divider" as const },
                { key: "layer-0", label: "No translation", onSelect: () => onLayer!(c.label, null) },
                ...layers.map((x) => ({
                  key: `layer-${x.id}`, label: `Translation · ${x.target_language} · ${x.method_label}`, onSelect: () => onLayer!(c.label, x.id),
                })),
              ] : []),
              ...(onMove ? [
                { type: "divider" as const },
                { key: "left", label: "Move left", icon: <ArrowLeftOutlined />, disabled: i === 0, onSelect: () => onMove(c.label, -1) },
                { key: "right", label: "Move right", icon: <ArrowRightOutlined />, disabled: i === columns.length - 1, onSelect: () => onMove(c.label, 1) },
              ] : []),
              ...(onRemove ? [{ key: "remove", label: "Take off the screen", icon: <CloseOutlined />, onSelect: () => onRemove(c.label) }] : []),
            ]} />
          </div>
        );
      })}
    </div>
  );
}

/** The layers a column offers, with the one shown first added when it is no longer offered (put away). */
function layerOptions(c: TimelineColumn) {
  const offered = c.translation_layers ?? [];
  return c.translation && !offered.some((x) => x.id === c.translation!.id)
    ? [c.translation, ...offered]
    : offered;
}
