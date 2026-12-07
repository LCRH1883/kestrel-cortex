import { Tooltip } from "antd";
import type { ReviewFlag } from "@caseorg/api-client/api";
import { StatusDot, TONE_CLASS, type Tone } from "./StatusDot";

// Short text and tone per review flag code (labels come from review.policy).
// Burnt orange only for the user's own "privileged — not for court" tag.
export const FLAG: Record<string, { short: string; tone: Tone }> = {
  sealed: { short: "Sealed", tone: "err" },
  privilege_asserted: { short: "Privileged — not for court", tone: "privileged" },
  privilege_disputed: { short: "Privilege disputed", tone: "warn" },
  privilege_potential: { short: "Privilege?", tone: "warn" },
  restricted: { short: "Restricted", tone: "warn" },
  // Informational only: a related email/attachment carries its own tag; nothing is blocked.
  family_hold: { short: "Related item tagged", tone: "neutral" },
  not_shareable: { short: "Not shareable", tone: "neutral" },
};

/**
 * Review tags computed server-side for this proceeding, as shaped marks with text.
 * `dots` shows only the marks (table cells); the label is the tooltip and the
 * accessible name. Privilege is the user's own "not for court" tag, never access control.
 */
export function FlagBadges({ flags, dots = false }: { flags?: ReviewFlag[]; dots?: boolean }) {
  if (!flags?.length) return null;
  if (dots) {
    return (
      <span className="dots" role="img" aria-label={flags.map((f) => f.label).join(", ")}>
        {flags.map((f) => (
          <Tooltip key={f.code} title={f.label}>
            <span className={`dot ${TONE_CLASS[FLAG[f.code]?.tone ?? "neutral"]}`} />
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
