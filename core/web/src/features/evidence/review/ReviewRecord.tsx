import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import type { ItemReview } from "../../inbox/types";
import { StatusDot } from "../StatusDot";
import { when } from "./reviewActions";

const DESTINATION_LABEL: Record<string, string> = {
  ui: "Case work in the app",
  local_ai: "AI on this computer",
  hosted_ai: "Cloud AI / outside tools",
  export_private: "Private copy / export",
  export_shared: "Shared with court or parties",
};

const REASON_TEXT: Record<string, string> = {
  ok: "Allowed",
  sealed: "Blocked: sealed",
  privilege_asserted: "Kept out: you marked it privileged (not for court)",
  privilege_disputed: "Kept out: privilege disputed",
  privilege_potential: "Kept out: possible privilege, needs review",
  restricted: "Blocked: use restriction",
  family_hold: "Note: its email or an attachment is tagged separately",
  not_shareable: "Blocked: not approved for sharing",
  no_grant: "Not assigned to this proceeding",
};

/** The email or archive the item belongs to, and what it contains. */
export function FamilySection({ review: d, proceeding }: { review: ItemReview; proceeding?: string }) {
  const { parents, children, parents_hidden, children_hidden } = d.family;
  if (!parents.length && !children.length && !parents_hidden && !children_hidden) return null;
  return (
    <PanelSection title="Email / family">
      {parents.map((m) => (
        <div key={`p-${m.label}-${m.filename}`}>
          Part of <FamilyRef proceeding={proceeding} label={m.label} email={m.role !== "archive_member"} />{" "}
          {m.title} <span className="muted">· {m.role}</span>
        </div>
      ))}
      {children.map((m) => (
        <div key={`c-${m.label}-${m.filename}`}>
          Contains <FamilyRef proceeding={proceeding} label={m.label} email={m.role === "embedded_message"} />{" "}
          {m.filename || m.title} <span className="muted">· {m.role}</span>
        </div>
      ))}
      {!!(parents_hidden || children_hidden) && (
        <p className="note">Other family members exist but are not part of {proceeding}.</p>
      )}
    </PanelSection>
  );
}

/**
 * A family member's label; a link when the panel is shown inside a proceeding. `email` says the
 * member is a message (an attachment's or inline part's parent, or an embedded message).
 */
function FamilyRef({ proceeding, label, email }: { proceeding?: string; label: string; email: boolean }) {
  const text = <span className="mono">{label}</span>;
  if (!proceeding) return text;
  return (
    <RefLink to={email ? correspondenceUrl(proceeding, label) : evidenceUrl(proceeding, label)}
      title={email ? "Open this message" : "Open the evidence details"}>{text}</RefLink>
  );
}

export function DestinationsSection({ review: d, proceeding }: { review: ItemReview; proceeding?: string }) {
  const rows = Object.entries(d.destinations);
  if (!proceeding || !rows.length) return null;
  return (
    <PanelSection title={`Where this can go from ${proceeding}`}>
      <PropertyList labelWidth={150}>
        {rows.map(([dest, v]) => {
          const why = REASON_TEXT[v.reason_code] ?? v.reason_code;
          return (
            <Prop key={dest} label={DESTINATION_LABEL[dest] ?? dest}>
              <StatusDot tone={v.allowed ? (v.reason_code === "ok" ? "ok" : "warn") : "err"} title={why}>
                {v.allowed ? (v.reason_code === "ok" ? "Allowed" : "Allowed, flagged") : "Kept back"}
              </StatusDot>
              {!v.allowed && <p className="note">{why}</p>}
            </Prop>
          );
        })}
      </PropertyList>
    </PanelSection>
  );
}

export function ReviewHistory({ review: d }: { review: ItemReview }) {
  const history = [
    ...d.relevance.map((r) => ({
      at: r.reviewed_at, key: `r${r.id}`, current: r.current, who: r.reviewer, note: r.rationale,
      text: `Relevance: ${r.relevance_label}${r.proceeding ? ` (${r.proceeding})` : ""}`,
    })),
    ...d.privilege.map((p) => ({
      at: p.reviewed_at, key: `p${p.id}`, current: p.current, who: p.reviewer, note: p.private_rationale,
      text: `Privilege review: ${p.state_label}${p.grounds_labels.length ? ` — ${p.grounds_labels.join(", ")}` : ""}${
        p.proceeding ? ` (${p.proceeding})` : ""}`,
    })),
  ].sort((a, b) => b.at.localeCompare(a.at));
  return (
    <PanelSection title="History" count={history.length}>
      {!history.length ? <span className="muted">No review recorded yet.</span> : (
        <ul className="history">
          {history.map((h) => (
            <li key={h.key} className={h.current ? undefined : "is-replaced"}>
              <span>{h.text}{!h.current && <span className="muted"> · replaced</span>}</span>
              <span className="meta"><span className="num">{when(h.at)}</span> · {h.who}{h.note ? ` · ${h.note}` : ""}</span>
            </li>
          ))}
        </ul>
      )}
    </PanelSection>
  );
}
