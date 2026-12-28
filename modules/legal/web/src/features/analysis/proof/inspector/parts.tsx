import { DeleteOutlined } from "@caseorg/ui/icons";
import { Popconfirm } from "antd";
import { Link } from "react-router-dom";
import type { ReactNode } from "react";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { Dot, TextAction } from "../../../claims/ui";
import { directionWord } from "../forms/common";
import { REVIEW_TEXT } from "../mutations";
import type { InferencePayload, ProofFlag, ProofNode } from "../types";
import { KIND_WORD, nameOf, SIDE_WORD, type Ctx } from "./context";

const cap = (s: string) => s[0].toUpperCase() + s.slice(1).replace(/_/g, " ");

/** "2 things to review", when anything is. */
export function FlagsChip({ n }: { n: number }) {
  return n > 0 ? <StatusChip tone="warn">{n} {n === 1 ? "thing" : "things"} to review</StatusChip> : null;
}

/** The top of the details of a record on the map: its label, title, state, buttons, and where the record itself is. */
export function RecordHead({ node, actions }: { node: ProofNode; actions?: ReactNode }) {
  const id = node.record.local_id;
  const label = id && <span className="id">{id}</span>;
  return (
    <ItemHead
      label={label && (node.href ? <Link className="ref-link" to={node.href}>{label}</Link> : label)}
      meta={[KIND_WORD[node.kind], node.sublabel].filter(Boolean).join(" · ")}
      title={id && node.label.startsWith(`${id} `) ? node.label.slice(id.length + 1) : node.label}
      status={node.flags.length > 0 ? <FlagsChip n={node.flags.length} /> : undefined}
      actions={actions}
    >
      <PropertyList labelWidth={104}>
        {node.side && <Prop label="Side">{SIDE_WORD[node.side] ?? node.side}</Prop>}
        {/* Only steps a party can advance have a proponent; elements and other records never do. */}
        {node.proponent !== undefined && (node.kind === "inference" || node.kind === "argument") && (
          <Prop label="Put forward by">{node.proponent || "Working step (no party)"}</Prop>
        )}
        {node.review_status && <Prop label="Review">{REVIEW_TEXT[node.review_status] ?? node.review_status}</Prop>}
        {node.dispute_state && <Prop label="Dispute">{cap(node.dispute_state)}</Prop>}
        {node.href && <Prop label="Record"><Link to={node.href}>Open the record</Link></Prop>}
      </PropertyList>
    </ItemHead>
  );
}

export function FlagList({ ctx, flags }: { ctx: Ctx; flags: (ProofFlag | string)[] }) {
  if (!flags.length) return null;
  return (
    <PanelSection title="Things to review" count={flags.length}>
      <ul className="pfi-flags an-pad" aria-label="Review prompts">
        {flags.map((f, i) => {
          const flag = typeof f === "string" ? { text: f, refs: [] as string[], code: "" } : f;
          return (
            <li key={i} className="pfi-flag">
              <Dot kind="warn" label="Needs review" />
              <span>
                <span className="pfi-flag-text">{flag.text}</span>
                {flag.refs.length > 0 && (
                  <span className="pfi-flag-refs">
                    {flag.refs.map((r) => {
                      const n = ctx.nodes.get(r);
                      const e = n ? undefined : ctx.proof?.edges.find((x) => x.id === r);
                      if (!n && !e) return null;
                      return (
                        <TextAction key={r} onClick={() => ctx.onSelect(r)}>
                          {n ? nameOf(n, r) : `link ${nameOf(ctx.nodes.get(e!.source), e!.source)} → ${nameOf(ctx.nodes.get(e!.target), e!.target)}`}
                        </TextAction>
                      );
                    })}
                  </span>
                )}
              </span>
            </li>
          );
        })}
      </ul>
      <p className="an-pad an-note">A prompt says what to look at again. It does not decide that anything fails.</p>
    </PanelSection>
  );
}

export function SourceList({ ctx, sources, onRemove }: { ctx: Ctx; sources: InferencePayload["sources"]; onRemove: (id: number) => void }) {
  if (!sources.length) return <div className="an-pad an-none">No source cited.</div>;
  return (
    <ul className="an-uses an-pad">
      {sources.map((s) => {
        const use = s.evidence_use_id ? ctx.data.uses.find((u) => u.id === s.evidence_use_id) : undefined;
        // The payload carries its own reader link; fall back to the evidence use list.
        const link = (s as { source?: { label: string; version: number; page: number | null; anchor: number } | null }).source
          ?? (use ? { label: use.label, version: use.version, page: use.page_start, anchor: use.anchor_id } : null);
        const dot = s.direction === "supports" ? "supports" : s.direction === "challenges" ? "contradicts" : "context";
        return (
          <li key={s.id} className="pfi-source">
            <div className="pfi-source-head">
              <Dot kind={dot} label={directionWord(s.direction)} />
              <span className="pfi-grow">
                {link ? (
                  <button type="button" className="ref-link pfi-ref" title="Open beside the map" onClick={() => ctx.onOpenSource(link)}>
                    <span className="id">{s.label}</span>
                  </button>
                ) : <span className="id">{s.label}</span>}{" "}
                <span className="cl-meta">{directionWord(s.direction)}</span>
              </span>
              <Popconfirm title="Remove this cited source?" description="The passage and its evidence use stay." okText="Remove" onConfirm={() => onRemove(s.id)}>
                <TextAction icon={<DeleteOutlined />} aria-label="Remove cited source" />
              </Popconfirm>
            </div>
            {s.explanation && <div className="an-note">{s.explanation}</div>}
          </li>
        );
      })}
    </ul>
  );
}
