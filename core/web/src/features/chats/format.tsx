import {
  BarChartOutlined,
  CommentOutlined,
  DeleteOutlined,
  EditOutlined,
  EnvironmentOutlined,
  IdcardOutlined,
  InfoCircleOutlined,
  MessageOutlined,
  MobileOutlined,
  PaperClipOutlined,
  PhoneOutlined,
  TeamOutlined,
  WhatsAppOutlined,
} from "@caseorg/ui/icons";
import type { ReactNode } from "react";
import { currentDateStyle, styleDate } from "@caseorg/ui/time/zoneTime";
import type { ChatMessage, MessageKind, Platform, SourceStatus, TzStatus } from "./types";

const PLATFORM_ICON: Record<Platform, ReactNode> = {
  whatsapp: <WhatsAppOutlined />,
  sms: <MobileOutlined />,
  teams: <TeamOutlined />,
  kakao: <CommentOutlined />,
  other: <MessageOutlined />,
};

/** The platform's icon alone, where its name stands nearby. */
export const PlatformIcon = ({ platform }: { platform: Platform }) => PLATFORM_ICON[platform] ?? PLATFORM_ICON.other;

/** Platform as icon + word. */
export function PlatformMark({ platform, label }: { platform: Platform; label: string }) {
  return (
    <span className="chat-platform">
      <span aria-hidden>{PLATFORM_ICON[platform] ?? PLATFORM_ICON.other}</span> {label}
    </span>
  );
}

const STATUS_MARK: Record<SourceStatus, string> = {
  pending: "m-pending",
  ready: "m-ok",
  needs_review: "m-warn",
  failed: "m-err",
};

/** Source or parse status as a shaped mark + word, never colour alone. */
export function StatusMark({ status, label, running }: { status: string; label: string; running?: boolean }) {
  const mark = running ? "m-running" : (STATUS_MARK[status as SourceStatus] ?? "m-pending");
  return (
    <span className="chat-status">
      <span className={`dot ${mark}`} aria-hidden /> {label}
    </span>
  );
}

const RUN_LABEL: Record<string, string> = {
  pending: "Waiting",
  running: "Reading",
  ready: "Ready",
  needs_review: "Needs review",
  failed: "Failed",
};

export const runStatusLabel = (s: string) => RUN_LABEL[s] ?? s;

export const TZ_LABEL: Record<TzStatus, string> = {
  ok: "Normal",
  ambiguous: "Clock went back (two possible times)",
  nonexistent: "Clock went forward (time did not exist)",
  unparsed: "No time that could be read",
};

export const DIRECTION_LABEL: Record<string, string> = {
  "": "Unknown",
  sent: "Sent by owner",
  received: "Received by owner",
};

export const PRECISION_LABEL: Record<string, string> = {
  second: "To the second",
  minute: "To the minute",
};

export const DATE_ORDER_OPTIONS = [
  { value: "", label: "Detect" },
  { value: "ymd", label: "Year-month-day" },
  { value: "dmy", label: "Day-month-year" },
  { value: "mdy", label: "Month-day-year" },
];

const KIND: Partial<Record<MessageKind, { icon: ReactNode; word: string }>> = {
  media: { icon: <PaperClipOutlined />, word: "Attachment" },
  media_missing: { icon: <PaperClipOutlined />, word: "Media not included" },
  system: { icon: <InfoCircleOutlined />, word: "System" },
  deleted: { icon: <DeleteOutlined />, word: "Deleted" },
  call: { icon: <PhoneOutlined />, word: "Call" },
  location: { icon: <EnvironmentOutlined />, word: "Location" },
  poll: { icon: <BarChartOutlined />, word: "Poll" },
  contact: { icon: <IdcardOutlined />, word: "Contact card" },
};

function presence(p: boolean | null | undefined) {
  if (p === true) return "included";
  if (p === false) return "not included";
  return "not checked";
}

/** Kind, attachments and "edited" as icon + word markers. Nothing for a plain text message.
 * `part` splits them: "state" (edited, deleted) beside the time, "content" under the text. */
export function KindMarkers({ m, part }: { m: Pick<ChatMessage, "kind" | "media" | "edited">; part?: "state" | "content" }) {
  const isState = m.kind === "deleted";
  // A system line says so where the sender stands.
  const kind = part && ((part === "state") !== isState || m.kind === "system") ? undefined : KIND[m.kind];
  const media = part === "state" ? [] : m.media ?? [];
  const edited = m.edited && part !== "content";
  if (!kind && !media.length && !edited) return null;
  return (
    <span className="chat-markers">
      {kind && !(m.kind === "media" && media.length) && (
        <span className="chat-marker">
          <span aria-hidden>{kind.icon}</span> {kind.word}
        </span>
      )}
      {media.map((r, i) => (
        <span key={i} className={`chat-marker${r.present === false ? " chat-marker-missing" : ""}`}>
          <PaperClipOutlined aria-hidden /> <span className="chat-file">{r.name || "(no name)"}</span>
          <span className="muted"> · {presence(r.present)}</span>
        </span>
      ))}
      {edited && (
        <span className="chat-marker">
          <EditOutlined aria-hidden /> Edited
        </span>
      )}
    </span>
  );
}

const pad = (n: number) => String(n).padStart(2, "0");

/** "2026-03-03T14:03:05" (device-local, no zone) -> parts, without the browser's zone interfering. */
function localParts(iso: string | null) {
  const m = iso?.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?/);
  if (!m) return null;
  return { y: +m[1], mo: +m[2], d: +m[3], h: m[4], mi: m[5], s: m[6] ?? "00" };
}

/** The source's own clock: "14:03" (or "14:03:05" when the export has seconds). */
export function localTime(m: Pick<ChatMessage, "sent_local" | "precision">) {
  const p = localParts(m.sent_local);
  if (!p) return null;
  return m.precision === "second" ? `${p.h}:${p.mi}:${p.s}` : `${p.h}:${p.mi}`;
}

/** Calendar day on the source's clock, for day dividers: "2026-03-03". */
export function localDay(iso: string | null) {
  const p = localParts(iso);
  return p ? `${p.y}-${pad(p.mo)}-${pad(p.d)}` : null;
}

const DAY_FMT = new Intl.DateTimeFormat("en-GB", {
  weekday: "short",
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

/** "2026-03-03" -> "Tue 3 Mar 2026". */
export function dayLabel(day: string) {
  const [y, mo, d] = day.split("-").map(Number);
  return DAY_FMT.format(new Date(Date.UTC(y, mo - 1, d))).replace(",", "");
}

/** "3 Mar 2026, 14:03:05", the date in the chosen style. */
const stamp = (day: string, time: string) => `${day}${currentDateStyle() === "D MMM YYYY" ? "," : ""} ${time}`;

/** Full local time as written by the device, no zone conversion: "3 Mar 2026, 14:03:05". */
export function localFull(iso: string | null) {
  const p = localParts(iso);
  return p ? stamp(styleDate(p.y, p.mo, p.d), `${p.h}:${p.mi}:${p.s}`) : null;
}

/** The same to the minute: "3 Mar 2026, 14:03". */
export function localMinute(iso: string | null) {
  const p = localParts(iso);
  return p ? stamp(styleDate(p.y, p.mo, p.d), `${p.h}:${p.mi}`) : null;
}

/** An instant in UTC: "3 Mar 2026, 13:03:05 UTC". */
export function utc(iso: string | null | undefined) {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${stamp(utcDate(iso), d.toISOString().slice(11, 19))} UTC`;
}

/** A date for coverage ranges: "3 Mar 2026" (UTC). */
export function utcDate(iso: string | null | undefined) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : styleDate(d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate());
}

export function coverage(start: string | null, end: string | null) {
  if (!start && !end) return "No dates";
  const a = utcDate(start);
  const b = utcDate(end);
  return a === b ? a : `${a} – ${b}`;
}

export function bytes(n: number | null | undefined) {
  if (n == null) return "–";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export const plural = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
