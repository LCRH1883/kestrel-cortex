import { useEffect, useState } from "react";
import { EdgeView } from "./inspector/EdgeView";
import { ModeView } from "./inspector/ModeView";
import { NodeView, Overview } from "./inspector/NodeView";
import type { Ctx, Mode, SetMode } from "./inspector/context";
import { useAfterWrite, usePickerData } from "./mutations";
import type { ProofInspectorProps } from "./types";
import "../analysis.css";
import "./forms.css";

/** Right panel "Details" for the proof map: the selection in words, its reasoning, and the forms that change it. */
export function ProofInspector({ code, proof, selected, onSelect, action, connectRequest, onConnectHandled, newStep, onScope, onOpenSource, onChanged }: ProofInspectorProps) {
  const [mode, setModeState] = useState<Mode>({ kind: "view" });
  // A form belongs to the selection it was opened on, except one opened from a drawn connection.
  const [owner, setOwner] = useState<string | null>(selected);
  const [sticky, setSticky] = useState(false);
  if (owner !== selected) {
    setOwner(selected);
    if (mode.kind !== "view" && !sticky) setModeState({ kind: "view" });
    setSticky(false);
  }
  const setMode: SetMode = (m) => {
    setSticky(false);
    setModeState(m);
  };

  useEffect(() => {
    if (!connectRequest) return;
    setModeState({ kind: "connect", source: connectRequest.source, target: connectRequest.target });
    setSticky(true);
    onConnectHandled();
  }, [connectRequest, onConnectHandled]);
  // The header's "Add reasoning step", counted so each click opens a fresh form.
  useEffect(() => {
    if (!newStep) return;
    setModeState({ kind: "new-step" });
    setSticky(true);
  }, [newStep]);

  const claim = proof?.scope.claim?.local_id ?? (proof?.scope.kind === "claim" ? (proof.scope.local_id ?? undefined) : undefined);
  const data = usePickerData(code, claim);
  const afterWrite = useAfterWrite(code, onChanged);
  const premise = action?.kind === "premise" && data.propositions.some((p) => `prop:${p.id}` === action.target)
    ? action.target : undefined;
  const rebuttal = action?.kind === "rebuttal" && proof?.nodes.some((n) => n.kind === "inference" && n.record.local_id === action.target)
    ? action.target : undefined;
  useEffect(() => {
    if (premise) setModeState({ kind: "use-as-premise", premise });
    if (rebuttal) setModeState({ kind: "challenge", step: rebuttal, prefill: { kind: "rebuttal" } });
  }, [premise, rebuttal]);
  const nodes = new Map((proof?.nodes ?? []).map((n) => [n.id, n]));
  const edges = new Map((proof?.edges ?? []).map((e) => [e.id, e]));
  const ctx: Ctx = { code, proof, nodes, data, setMode, onSelect, onScope, onOpenSource, afterWrite, claim };
  const back = () => setMode({ kind: "view" });

  if (mode.kind !== "view") return <div className="pfi-inspector"><ModeView ctx={ctx} mode={mode} back={back} /></div>;

  const node = selected ? nodes.get(selected) : undefined;
  const edge = selected && !node ? edges.get(selected) : undefined;
  return (
    <div className="pfi-inspector">
      {node ? <NodeView ctx={ctx} node={node} /> : edge ? <EdgeView ctx={ctx} edge={edge} /> : <Overview ctx={ctx} selected={selected} />}
    </div>
  );
}
