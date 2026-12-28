import { LockOutlined } from "@caseorg/ui/icons";
import { Tooltip } from "antd";
import type { ReviewFlag } from "@caseorg/api-client/api";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { StatusDot, TONE_CLASS, type Tone } from "./StatusDot";

// Short text and tone per review flag code (labels come from review.policy).
// Burnt orange only for the user's own "privileged — not for court" tag.
export const FLAG: Record<string, { short: string; tone: Tone; worded?: boolean }> = {
  sealed: { short: "Sealed", tone: "err" },
  privilege_asserted: { short: "Privileged — not for court", tone: "privileged" },
  privilege_disputed: { short: "Privilege disputed", tone: "warn" },
  privilege_potential: { short: "Privilege not decided", tone: "warn" },
  restricted: { short: "Restricted", tone: "warn" },
  // Informational only: a related email/attachment carries its own tag; nothing is blocked.
  family_hold: { short: "Related item tagged", tone: "neutral" },
  not_shareable: { short: "Not shareable", tone: "neutral" },
  // From another app (documents.item_flags): a copy whose source changed after it was made. Shown with its words
  // even in a table cell, because the mark alone looks like any other warning.
  source_changed: { short: "Source changed", tone: "warn", worded: true },
  // Passages that wait for a person after the document's text was read again (citations.review_state).
  passages_to_check: { short: "Check passages", tone: "warn", worded: true },
};

/**
 * Review tags computed server-side for this proceeding, as shaped marks with text.
 * `dots` shows only the marks (table cells); the label is the tooltip and the
 * accessible name. A `worded` flag keeps its short text beside the mark there too.
 * Privilege is the user's own "not for court" tag, never access control.
 */
export function FlagBadges({ flags, dots = false }: { flags?: ReviewFlag[]; dots?: boolean }) {
  if (!flags?.length) return null;
  if (dots) {
    return (
      <span className="dots" role="img" aria-label={flags.map((f) => f.label).join(", ")}>
        {flags.map((f) => (
          <Tooltip key={f.code} title={f.label}>
            {FLAG[f.code]?.worded ? (
              <span className="status-dot">
                <span className={`dot ${TONE_CLASS[FLAG[f.code].tone]}`} />
                <span className="status-dot__text">{FLAG[f.code].short}</span>
              </span>
            ) : (
              <span className={`dot ${TONE_CLASS[FLAG[f.code]?.tone ?? "neutral"]}`} />
            )}
          </Tooltip>
        ))}
      </span>
    );
  }
  return (
    <span className="dot-list">
      {flags.map((f) => (
        <StatusDot key={f.code} tone={FLAG[f.code]?.tone ?? "neutral"} title={f.label}>
          {FLAG[f.code]?.short ?? f.label}
        </StatusDot>
      ))}
    </span>
  );
}

const CHIP: Partial<Record<Tone, "ok" | "warn" | "bad">> = { ok: "ok", warn: "warn", err: "bad" };

/** The same tags as chips, for the top of an item's details. */
export function FlagChips({ flags }: { flags?: ReviewFlag[] }) {
  return (flags ?? []).map((f) => {
    const flag = FLAG[f.code];
    const text = flag?.short ?? f.label;
    if (flag?.tone === "privileged") return <span key={f.code} className="ev-privileged-chip" title={f.label}><LockOutlined />{text}</span>;
    return <StatusChip key={f.code} tone={CHIP[flag?.tone ?? "neutral"]} title={f.label}>{text}</StatusChip>;
  });
}
