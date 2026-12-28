import { Tooltip } from "antd";
import { createContext, useContext, type ButtonHTMLAttributes, type ReactNode } from "react";
import type { Stance } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { binderLocationUrl } from "@caseorg/ui/links/urls";
import { STANCE_WORD } from "./claimWords";
import { paperLabel, type PaperPlace } from "./legalApi";
import "./claims.css";

/** A coloured 8px dot that always travels with its text (colour is never the only signal). */
export function Dot({ kind, label }: { kind: string; label?: string }) {
  return <span className={`dot d-${kind}`} aria-hidden title={label} />;
}

export const STANCE_TEXT: Record<Stance, { label: string; short: string }> = {
  alleges: { label: "Alleges", short: "Alleges" },
  admits: { label: "Admits", short: "Admits" },
  denies: { label: "Denies", short: "Denies" },
  partly: { label: "Admits in part", short: "In part" },
  no_knowledge: { label: "Outside knowledge", short: "Not known" },
  not_answered: { label: "Not answered", short: "No answer" },
};

/** A party's stance as a dot plus text. */
export function StanceDot({ stance, party, short }: { stance: Stance; party?: string; short?: boolean }) {
  const s = STANCE_TEXT[stance];
  return (
    <span className="cl-stance" title={party ? `${party}: ${s.label}` : s.label}>
      <Dot kind={stance} />
      <span className="cl-stance-text">
        {party && !short ? `${party}: ` : ""}
        {short ? s.short : s.label}
      </span>
    </span>
  );
}

/** A party's answer as one word with its mark: "Denied", "Admitted", "In part", "No answer". */
export function StanceChip({ stance, title }: { stance: Stance; title?: string }) {
  return (
    <span className={`status-chip stance--${stance}`} title={title ?? STANCE_TEXT[stance].label}>
      {STANCE_WORD[stance]}
    </span>
  );
}

/** Small text button for row actions. */
export function TextAction({
  icon,
  children,
  className,
  ...rest
}: { icon?: ReactNode; children?: ReactNode } & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type="button" className={`cl-act${className ? ` ${className}` : ""}`} {...rest}>
      {icon}
      {children}
    </button>
  );
}

/** Where the cited page sits in this proceeding's printed binders, as one mono line. */
export function PaperLine({ code, paper }: { code: string; paper?: PaperPlace[] }) {
  if (!paper) return null;
  if (paper.length === 0) return <span className="cl-meta">No binder placement</span>;
  return (
    <span className="cl-meta">
      {paper.map((p, i) => (
        <span key={`${p.edition}-${p.volume}-${p.tab}-${p.leaf}`}>
          {i > 0 && "; "}
          <Tooltip
            title={`${p.binder}${p.frozen ? " (frozen edition)" : " (draft edition)"}${
              p.printed_label ? ` · printed page ${p.printed_label}` : ""
            }${p.alias ? ` · ${p.alias}` : ""}`}
          >
            <span className="mono nowrap">
              <RefLink
                to={binderLocationUrl(code, { edition: p.edition, volume: p.volume, tab: p.tab, leaf: p.leaf })}
                title="Open this binder location"
              >
                {paperLabel(p)}
              </RefLink>
              {!p.frozen && <span className="muted"> draft</span>}
            </span>
          </Tooltip>
        </span>
      ))}
    </span>
  );
}

/**
 * Forms that edit the claim open in the workbench's right panel (not in modals).
 * The workbench provides this; without it, forms render where they are asked for.
 */
export interface PanelForm {
  key: string;
  title: string;
  node: ReactNode;
}
export const PanelFormContext = createContext<{ open: (f: PanelForm) => void; close: (key?: string) => void } | null>(
  null,
);
export const usePanelForm = () => useContext(PanelFormContext);
