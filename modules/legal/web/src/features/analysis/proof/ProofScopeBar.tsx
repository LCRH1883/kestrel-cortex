import { CheckOutlined } from "@caseorg/ui/icons";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import type { ArgumentRow } from "../../claims/legalApi";
import type { ElementRow } from "../api";
import { elementReviewWord } from "../elementReviewWords";
import type { ProofRequest, ScopeKind } from "./api";
import { sideWords } from "./nodes";

export interface StepRow {
  local_id: string;
  node: string; // "inference:<id>"
  text: string;
  flags: number;
}

/** "Show": the whole claim, or only one of its elements, arguments or reasoning steps. */
export function ProofScopeBar({ req, claim, elements, args, steps, stepsNote, onScope, onStep }: {
  req: ProofRequest;
  claim?: string;
  elements?: ElementRow[];
  args?: ArgumentRow[];
  steps?: StepRow[];
  stepsNote?: string;
  onScope: (kind: ScopeKind, id: string) => void;
  /** Picks a step: on the map when it is there, else the map of that step. */
  onStep: (s: StepRow) => void;
}) {
  const is = (kind: ScopeKind, id: string | number) => req.scope?.kind === kind && req.scope.id === String(id);
  const ordered = [...(args ?? []).filter((a) => a.side !== "opposing"), ...(args ?? []).filter((a) => a.side === "opposing")];
  const argument = ordered.find((a) => is("argument", a.id));
  const step = req.scope?.kind === "inference" ? req.scope.id : undefined;
  return (
    <div className={(elements?.length ?? 0) > 4 ? "pf-bar" : "pf-bar is-one-row"} role="toolbar" aria-label="What the map shows">
      <span className="pf-bar-label">Show</span>
      {claim && <Pill on={is("claim", claim)} onClick={() => onScope("claim", claim)}>Whole claim</Pill>}
      {(elements ?? []).map((e) => (
        <Pill key={e.id} on={is("element", e.id)} onClick={() => onScope("element", String(e.id))}
          title={[e.label, elementReviewWord(e.review_status)].filter(Boolean).join(" · ")}>
          {e.label}
        </Pill>
      ))}
      {ordered.length > 0 && (
        <MoreMenu label={argument ? `Argument: ${argument.title}` : `Arguments, ${ordered.length}`} className={argument ? "pf-pick is-on" : "pf-pick"}
          selectedKeys={argument ? [String(argument.id)] : undefined}
          items={ordered.map((a) => ({
            key: String(a.id), label: `${a.title} · ${sideWords(a.side) ?? a.side_label}`, onSelect: () => onScope("argument", String(a.id)),
          }))}>
          <span className="pf-pick-text">{argument ? argument.title : "Arguments"}</span>
          {!argument && <span className="num">{ordered.length}</span>}
        </MoreMenu>
      )}
      {!!steps?.length && (
        <MoreMenu label={step ? `Reasoning step: ${step}` : `Reasoning steps, ${steps.length}`} className={step ? "pf-pick is-on" : "pf-pick"}
          selectedKeys={step ? [step] : undefined}
          items={steps.map((s) => ({
            key: s.local_id,
            label: `${s.local_id} · ${s.text.length > 70 ? `${s.text.slice(0, 70)}…` : s.text}${s.flags ? ` · ${s.flags} to review` : ""}`,
            onSelect: () => onStep(s),
          }))}>
          <span className="pf-pick-text">{step ? `Only ${step}` : "Steps"}</span>
          {!step && <span className="num">{steps.length}</span>}
        </MoreMenu>
      )}
      {stepsNote && <span className="cl-meta">{stepsNote}</span>}
    </div>
  );
}

function Pill({ on, onClick, title, children }: { on: boolean; onClick: () => void; title?: string; children: string }) {
  return (
    <button type="button" className={`pf-pill${on ? " is-on" : ""}`} aria-pressed={on} title={title ?? children} onClick={onClick}>
      {on && <CheckOutlined aria-hidden />}
      <span>{children}</span>
    </button>
  );
}
