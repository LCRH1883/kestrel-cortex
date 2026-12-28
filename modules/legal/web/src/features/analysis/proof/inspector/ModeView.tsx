import { App as AntApp } from "antd";
import type { ReactNode } from "react";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { ReliefLinkForm, RulingLinkForm } from "../court/forms";
import { ChallengeForm } from "../forms/ChallengeForm";
import { WriteError } from "../forms/common";
import { EditInferenceForm, InferenceForm } from "../forms/InferenceForm";
import { AddGroupForm, AddPremiseForm, AuthorityLinkForm, CiteSourceForm, PremiseNoteForm, UseAsPremiseForm } from "../forms/StepForms";
import type { InferencePayload } from "../types";
import { ConnectView } from "./ConnectView";
import { useStep, type Ctx, type Mode } from "./context";

function StepLoader({ ctx, localId, children }: { ctx: Ctx; localId: string; children: (s: InferencePayload, reload: () => void) => ReactNode }) {
  const q = useStep(ctx.code, localId);
  if (q.data) return <>{children(q.data, () => q.refetch())}</>;
  return <div className="an-pad an-note">{q.isError ? <WriteError error={q.error} /> : "Loading the step…"}</div>;
}

export function ModeView({ ctx, mode, back }: { ctx: Ctx; mode: Exclude<Mode, { kind: "view" }>; back: () => void }) {
  const { code, data } = ctx;
  const { message } = AntApp.useApp();
  const done = () => {
    ctx.afterWrite();
    back();
  };
  const linked = (joined: string[]) => {
    if (!joined.some((id) => ctx.nodes.has(id)))
      message.info("Linked. It shows on a map that includes the record you linked it to; this map does not.", 6);
    done();
  };
  switch (mode.kind) {
    case "relief-link":
      return (
        <PanelSection title="Link relief sought">
          <ReliefLinkForm code={code} data={data} relief={mode.relief} target={mode.target} onDone={linked} onCancel={back} />
        </PanelSection>
      );
    case "ruling-link":
      return (
        <PanelSection title="Link a court ruling">
          <RulingLinkForm code={code} data={data} term={mode.term} target={mode.target} onDone={linked} onCancel={back} />
        </PanelSection>
      );
    case "connect":
      return <ConnectView ctx={ctx} source={mode.source} target={mode.target} back={back} />;
    case "new-step":
      return (
        <PanelSection title="New reasoning step">
          {mode.intro && <p className="an-pad an-note">{mode.intro}</p>}
          <InferenceForm code={code} data={data} prefill={mode.prefill} onCancel={back}
            onDone={(p) => {
              ctx.afterWrite();
              back();
              ctx.onSelect(`inference:${p.id}`);
            }} />
        </PanelSection>
      );
    case "edit-step":
      return (
        <PanelSection title={`Edit ${mode.step}`}>
          <StepLoader ctx={ctx} localId={mode.step}>
            {(s, reload) => <EditInferenceForm code={code} data={data} step={s} onDone={done} onCancel={back} onReload={reload} />}
          </StepLoader>
        </PanelSection>
      );
    case "add-group":
      return (
        <PanelSection title={`Add a premise group to ${mode.step}`}>
          <StepLoader ctx={ctx} localId={mode.step}>{(s) => <AddGroupForm code={code} step={s} onDone={done} onCancel={back} />}</StepLoader>
        </PanelSection>
      );
    case "add-premise":
      return (
        <PanelSection title={`Add a premise to ${mode.step}`}>
          {mode.intro && <p className="an-pad an-note">{mode.intro}</p>}
          <StepLoader ctx={ctx} localId={mode.step}>
            {(s) => <AddPremiseForm code={code} data={data} step={s} groupId={mode.groupId} fixed={mode.fixed} onDone={done} onCancel={back} />}
          </StepLoader>
        </PanelSection>
      );
    case "premise-note":
      return (
        <PanelSection title={`Note on a premise of ${mode.step}`}>
          <PremiseNoteForm code={code} premise={mode.premise} onDone={done} onCancel={back} />
        </PanelSection>
      );
    case "use-as-premise":
      return (
        <PanelSection title="Use as a premise">
          <UseAsPremiseForm code={code} data={data} premise={mode.premise} onDone={done} onCancel={back} />
        </PanelSection>
      );
    case "challenge":
      return (
        <PanelSection title={`Challenge ${mode.step}`}>
          {mode.intro && <p className="an-pad an-note">{mode.intro}</p>}
          <StepLoader ctx={ctx} localId={mode.step}>
            {(s) => (
              <ChallengeForm code={code} data={data} target={s} prefill={mode.prefill} onCancel={back}
                onDone={() => {
                  ctx.afterWrite();
                  back();
                  ctx.onSelect(`inference:${s.id}`);
                }} />
            )}
          </StepLoader>
        </PanelSection>
      );
    case "cite":
      return (
        <PanelSection title="Cite a source">
          <CiteSourceForm code={code} data={data} owner={mode.owner} onDone={done} onCancel={back} />
        </PanelSection>
      );
    case "authority":
      return (
        <PanelSection title={`Link authority to ${mode.step}`}>
          <StepLoader ctx={ctx} localId={mode.step}>{(s) => <AuthorityLinkForm code={code} step={s} onDone={done} onCancel={back} />}</StepLoader>
        </PanelSection>
      );
  }
}
