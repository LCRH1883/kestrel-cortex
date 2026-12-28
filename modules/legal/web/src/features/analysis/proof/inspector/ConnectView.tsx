import { Button } from "antd";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { courtConnection, type CourtMode } from "../court/connect";
import { InferenceForm } from "../forms/InferenceForm";
import type { ProofNode, ProofNodeKind } from "../types";
import { KIND_WORD, nameOf, refOf, type Ctx } from "./context";
import { ModeView } from "./ModeView";

type Decision =
  | CourtMode
  | { kind: "step"; premise: string; conclusion: string; existing: ProofNode[] }
  | { kind: "into-step"; step: ProofNode; canPremise: boolean; by: string }
  | { kind: "refuse"; why: string };

function decide(ctx: Ctx, sourceId: string, targetId: string): Decision {
  const s = ctx.nodes.get(sourceId);
  const t = ctx.nodes.get(targetId);
  if (!s || !t) return { kind: "refuse", why: "One end of the connection is not on the map any more." };
  if (s.id === t.id) return { kind: "refuse", why: "A record cannot be connected to itself." };
  const court = courtConnection(s, t);
  if (court) return court;
  const premiseKinds: ProofNodeKind[] = ["prop", "use", "inference"];
  if (premiseKinds.includes(s.kind) && (t.kind === "prop" || t.kind === "element" || t.kind === "claim")) {
    const existing = (ctx.proof?.edges ?? [])
      .filter((e) => e.kind === "CONCLUDES" && e.target === t.id && e.source !== s.id)
      .map((e) => ctx.nodes.get(e.source))
      .filter((n): n is ProofNode => !!n && !!n.record.local_id);
    return { kind: "step", premise: refOf(s), conclusion: refOf(t), existing };
  }
  if ([...premiseKinds, "argument"].includes(s.kind) && t.kind === "inference") {
    return { kind: "into-step", step: t, canPremise: s.kind !== "argument", by: refOf(s) };
  }
  if (s.kind === "element" || s.kind === "claim")
    return {
      kind: "refuse",
      why: `${KIND_WORD[s.kind]}s are what reasoning concludes on, not premises. Draw from a proposition, evidence use or step to it instead.`,
    };
  if (t.kind === "use" || t.kind === "anchor")
    return { kind: "refuse", why: "A source passage is cited by reasoning; nothing concludes on it. Draw from the source to a proposition or step instead." };
  if (s.kind === "pin" || t.kind === "pin")
    return { kind: "refuse", why: "Authority is linked from a reasoning step: select the step and choose “Link authority”." };
  if (s.kind === "challenge" || t.kind === "challenge")
    return { kind: "refuse", why: "A challenge is changed from its own details: select it to review it, cite a source or delete it." };
  return {
    kind: "refuse",
    why: `A ${KIND_WORD[s.kind].toLowerCase()} cannot be connected to a ${KIND_WORD[t.kind].toLowerCase()} on this map. A connection becomes either a reasoning step (from a proposition, evidence use or step to a proposition, element or allegation) or a premise or challenge of an existing step.`,
  };
}

export function ConnectView({ ctx, source, target, back }: { ctx: Ctx; source: string; target: string; back: () => void }) {
  const d = decide(ctx, source, target);
  const s = ctx.nodes.get(source);
  const t = ctx.nodes.get(target);
  const sn = nameOf(s, source);
  const tn = nameOf(t, target);
  if (d.kind === "refuse")
    return (
      <PanelSection title="This connection can't be made">
        <div className="an-pad">
          <p className="pfi-sentence" role="status">{d.why}</p>
          <p className="an-note">Nothing was changed.</p>
          <Button size="small" onClick={back}>Close</Button>
        </div>
      </PanelSection>
    );
  if (d.kind === "relief-link" || d.kind === "ruling-link") return <ModeView ctx={ctx} mode={d} back={back} />;
  if (d.kind === "into-step") {
    const local = d.step.record.local_id ?? "";
    return (
      <PanelSection title={`Connect ${sn} to ${tn}`}>
        <div className="an-pad">
          <p className="pfi-sentence" role="status">
            You drew a line from {sn} to the reasoning step {tn}. Choose what it means:
          </p>
          <div className="pfi-choices">
            <Button size="small"
              onClick={() => ctx.setMode({
                kind: "challenge", step: local, prefill: { kind: "undercutting", by: d.by },
                intro: `${sn} is recorded as raising the challenge. Nothing changes in ${tn} or in any evidence.`,
              })}>
              Challenge this step
            </Button>
            {d.canPremise && (
              <Button size="small"
                onClick={() => ctx.setMode({ kind: "add-premise", step: local, fixed: d.by, intro: `${sn} becomes a premise of ${tn}. Choose its group.` })}>
                Add as premise
              </Button>
            )}
            <Button size="small" type="text" onClick={back}>Cancel</Button>
          </div>
          {!d.canPremise && <p className="an-note">An argument can challenge a step; it cannot be a premise. Add its propositions as premises instead.</p>}
        </div>
      </PanelSection>
    );
  }
  return (
    <>
      <PanelSection title="Create a reasoning step">
        <div className="an-pad">
          <p className="pfi-sentence" role="status">
            You drew a line from {sn} to {tn}. A line between records is saved as a reasoning step: {sn} as a jointly required
            premise (group A) and {tn} as its conclusion. Write the reasoning and add any other premises it needs.
          </p>
          {d.existing.length > 0 && (
            <>
              <p className="an-note">Or add {sn} as a premise to an existing step concluding on {tn}:</p>
              <div className="pfi-choices">
                {d.existing.map((n) => (
                  <Button key={n.id} size="small"
                    onClick={() => ctx.setMode({ kind: "add-premise", step: n.record.local_id!, fixed: d.premise, intro: `${sn} becomes a premise of ${n.record.local_id}. Choose its group.` })}>
                    Add as premise to {n.record.local_id}
                  </Button>
                ))}
              </div>
            </>
          )}
        </div>
      </PanelSection>
      <PanelSection title="New reasoning step">
        <InferenceForm code={ctx.code} data={ctx.data} prefill={{ conclusion: d.conclusion, premises: [d.premise] }} onCancel={back}
          onDone={(p) => {
            ctx.afterWrite();
            back();
            ctx.onSelect(`inference:${p.id}`);
          }} />
      </PanelSection>
    </>
  );
}
