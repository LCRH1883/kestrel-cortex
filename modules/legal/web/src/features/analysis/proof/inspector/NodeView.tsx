import { AimOutlined, FileSearchOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { AcceptElement, ElementState } from "../../ElementReview";
import { proofApi as scopeApi, proofKeys } from "../api";
import { ReliefView, RulingView } from "../court/CourtView";
import { groupKindLabel } from "../mutations";
import type { ProofNode } from "../types";
import { ChallengeView } from "./ChallengeView";
import { KIND_WORD, nameOf, refOf, type Ctx } from "./context";
import { FlagList, RecordHead } from "./parts";
import { StepView } from "./StepView";

export function Overview({ ctx, selected }: { ctx: Ctx; selected: string | null }) {
  const flagged = (ctx.proof?.nodes ?? []).filter((n) => n.flags.length);
  return (
    <>
      <PanelSection title="What this map shows">
        <div className="an-pad">
          {selected && <p className="an-note">The selected record is not on this map any more.</p>}
          <p className="an-note">
            How the sources lead, step by step, to {ctx.proof?.scope.label ?? "the claim"}. Each box is what a side says. Only a box
            marked “Made by the court” shows what a court decided.
          </p>
          <div className="pfi-choices">
            <Button icon={<PlusOutlined />} onClick={() => ctx.setMode({ kind: "relief-link" })}>Relief sought</Button>
            <Button icon={<PlusOutlined />} onClick={() => ctx.setMode({ kind: "ruling-link" })}>Court ruling</Button>
          </div>
        </div>
      </PanelSection>
      {flagged.length > 0 && (
        <PanelSection title="Things to review" count={flagged.length}>
          {flagged.map((n) => (
            <ListRow key={n.id} title={nameOf(n, n.id)} meta={KIND_WORD[n.kind]} onClick={() => ctx.onSelect(n.id)}
              secondary={n.flags.map((f) => f.text).join(" ")} />
          ))}
        </PanelSection>
      )}
    </>
  );
}

/** A proposed element (e.g. from a claim template) in words, with Accept; reviewed or rejected ones say so. */
function ElementReviewSection({ ctx, node }: { ctx: Ctx; node: ProofNode }) {
  const claim = ctx.claim ?? "";
  const elements = useQuery({ queryKey: proofKeys.elements(ctx.code, claim), queryFn: () => scopeApi.elements(ctx.code, claim), enabled: !!claim });
  const row = elements.data?.find((e) => e.id === node.record.id);
  if (!row || row.review_status !== "proposed") return null;
  return (
    <PanelSection title="Element review">
      <div className="an-pad">
        <div>Review: <ElementState status={row.review_status} /></div>
        <p className="an-note">Added from a template or suggested, and not yet checked. Accepting records that you checked it; it is not a court finding.</p>
        <div className="an-actions"><AcceptElement code={ctx.code} element={row} /></div>
      </div>
    </PanelSection>
  );
}

/** Steps on the map that conclude on, or use as a premise, the given node. */
function RelatedSteps({ ctx, node }: { ctx: Ctx; node: ProofNode }) {
  const edges = ctx.proof?.edges ?? [];
  const concluding = edges.filter((e) => e.kind === "CONCLUDES" && e.target === node.id).map((e) => e.source);
  const using = edges.filter((e) => e.kind === "PREMISE" && e.source === node.id);
  if (!concluding.length && !using.length) return null;
  return (
    <PanelSection title="Reasoning steps" count={concluding.length + using.length}>
      {concluding.map((id) => {
        const n = ctx.nodes.get(id);
        return <ListRow key={`c-${id}`} title={nameOf(n, id)} meta="concludes here" secondary={n?.label} onClick={() => ctx.onSelect(id)} />;
      })}
      {using.map((e) => {
        const n = ctx.nodes.get(e.target);
        return (
          <ListRow key={`p-${e.id}`} title={nameOf(n, e.target)}
            meta={`uses this as a premise${e.group ? ` (group ${e.group.label}, ${e.group.kind_label || groupKindLabel(e.group.kind)})` : ""}`}
            secondary={n?.label} onClick={() => ctx.onSelect(e.target)} />
        );
      })}
    </PanelSection>
  );
}

export function NodeView({ ctx, node }: { ctx: Ctx; node: ProofNode }) {
  if (node.kind === "inference") return <StepView ctx={ctx} node={node} />;
  if (node.kind === "challenge") return <ChallengeView ctx={ctx} node={node} />;
  if (node.kind === "relief") return <ReliefView key={node.id} ctx={ctx} node={node} />;
  if (node.kind === "ruling") return <RulingView key={node.id} ctx={ctx} node={node} />;
  const canConclude = node.kind === "prop" || node.kind === "element" || node.kind === "claim";
  const canPremise = node.kind === "prop" || node.kind === "use";
  const more: ContextMenuItem[] = [
    ...(canPremise ? [{ key: "premise", label: "Use as a premise of…", icon: <PlusOutlined />,
      onSelect: () => ctx.setMode({ kind: "use-as-premise", premise: refOf(node) }) }] : []),
    ...(node.kind === "element" || node.kind === "argument" ? [{ key: "only", label: `Show only this ${node.kind}`, icon: <AimOutlined />,
      onSelect: () => ctx.onScope(node.kind as "element" | "argument", String(node.record.id)) }] : []),
    ...(canConclude ? [
      { key: "relief", label: "Add relief that rests on this…", icon: <PlusOutlined />,
        onSelect: () => ctx.setMode({ kind: "relief-link", target: refOf(node) }) },
      { key: "ruling", label: "Add a court ruling on this…", icon: <PlusOutlined />,
        onSelect: () => ctx.setMode({ kind: "ruling-link", target: refOf(node) }) },
    ] : []),
  ];
  const role = node.kind === "pin" ? pinRole(ctx, node) : null;
  return (
    <>
      <RecordHead node={node} actions={
        <>
          {node.source && (node.kind === "use" || node.kind === "anchor") && (
            <Button icon={<FileSearchOutlined />} onClick={() => ctx.onOpenSource(node.source!)}>Open source</Button>
          )}
          {canConclude && (
            <Button icon={<PlusOutlined />} title="Add a reasoning step concluding here" aria-label="Add a reasoning step concluding here"
              onClick={() => ctx.setMode({ kind: "new-step", prefill: { conclusion: refOf(node) } })}>
              Add step to here
            </Button>
          )}
          {more.length > 0 && <MoreMenu label="More actions for this record" items={more} />}
        </>
      } />
      {node.kind === "element" && <ElementReviewSection ctx={ctx} node={node} />}
      {node.kind === "pin" && (
        <PanelSection title="Role">
          <div className="an-pad">
            {role ? <span>{role.charAt(0).toUpperCase() + role.slice(1)}</span> : <span className="an-none">No role recorded.</span>}
            <p className="an-note">One authority can support one step and distinguish or limit another. It is linked to reasoning, not as proof of a fact.</p>
          </div>
        </PanelSection>
      )}
      <FlagList ctx={ctx} flags={node.flags} />
      <RelatedSteps ctx={ctx} node={node} />
    </>
  );
}

function pinRole(ctx: Ctx, node: ProofNode): string | null {
  const d = node.detail?.role;
  if (typeof d === "string") return d;
  return ctx.proof?.edges.find((e) => e.kind === "GOVERNED_BY" && e.source === node.id)?.role ?? null;
}
