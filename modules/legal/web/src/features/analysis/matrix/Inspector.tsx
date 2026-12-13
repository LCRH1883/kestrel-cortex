import { CheckSquareOutlined, DeleteOutlined, EditOutlined, PlusOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Popconfirm, Select } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import { CiteAuthorityModal } from "../../authorities/CiteAuthorityModal";
import { AuthorityUseRow } from "../../claims/AuthorityUseRow";
import { apiDelete } from "../../claims/legalApi";
import { StanceDot, TextAction } from "../../claims/ui";
import { TurnIntoTaskModal } from "@caseorg/core-web/features/tasks/TurnIntoTaskModal";
import { claimSidesText, ROLE_OPTIONS, type LinkRole, type LinkRow, type Matrix, type MatrixClaim } from "../api";
import { analysisHref } from "../selection";
import { ElementForm, PositionForm, PropositionForm } from "./forms";
import type { Selection } from "./IssueMatrix";
import { usePropositionActions, type MatrixRequest } from "./matrixMenus";

export type Mode =
  | { kind: "view" }
  | { kind: "edit" }
  | { kind: "add-element"; parentId: number | null }
  | { kind: "add-proposition"; elementId: number | null }
  | { kind: "add-position" };

interface Props {
  code: string;
  matrix: Matrix;
  claim: MatrixClaim;
  selected: Selection;
  onSelect: (s: Selection) => void;
  /** A form asked for from a row's context menu; opened once its row is the selection. */
  request?: MatrixRequest;
}

function findLink(claim: MatrixClaim, localId: string): LinkRow | undefined {
  return [...claim.propositions, ...claim.elements.flatMap((e) => e.propositions)].find(
    (l) => l.proposition.local_id === localId,
  );
}

/** Right panel "Details": what is selected in the matrix, with its edit forms docked here (no modals). */
export function Inspector({ code, matrix, claim, selected, onSelect, request }: Props) {
  const [mode, setMode] = useState<Mode>({ kind: "view" });
  const [modeKey, setModeKey] = useState("");
  const [asked, setAsked] = useState(0);
  const key = JSON.stringify(selected);
  // A form belongs to the record it was opened on.
  if (modeKey !== key) {
    setModeKey(key);
    if (mode.kind !== "view") setMode({ kind: "view" });
  } else if (request && request.n !== asked && JSON.stringify(request.sel) === key) {
    setAsked(request.n);
    setMode(request.mode);
  }
  const parties = matrix.parties;
  const done = () => setMode({ kind: "view" });

  if (mode.kind === "add-element")
    return (
      <PanelSection title={mode.parentId ? "New sub-element" : `New element of ${claim.local_id}`}>
        <ElementForm code={code} claim={claim.local_id} parentId={mode.parentId} parties={parties} onDone={done} />
      </PanelSection>
    );
  if (mode.kind === "add-proposition")
    return (
      <PanelSection title="New proposition">
        <PropositionForm
          code={code}
          claim={claim.local_id}
          elements={claim.elements}
          parties={parties}
          defaultElementId={mode.elementId}
          onDone={(id) => {
            done();
            if (id) onSelect({ kind: "proposition", localId: id });
          }}
        />
      </PanelSection>
    );

  if (selected.kind === "element") {
    const e = claim.elements.find((x) => x.id === selected.id);
    if (!e) return <ClaimView code={code} claim={claim} setMode={setMode} />;
    if (mode.kind === "edit")
      return (
        <PanelSection title="Edit element">
          <ElementForm code={code} claim={claim.local_id} element={e} parties={parties} onDone={done} />
        </PanelSection>
      );
    return <ElementView code={code} claim={claim} elementId={e.id} setMode={setMode} onSelect={onSelect} />;
  }

  if (selected.kind === "proposition") {
    const link = findLink(claim, selected.localId);
    if (!link) return <ClaimView code={code} claim={claim} setMode={setMode} />;
    const p = link.proposition;
    if (mode.kind === "edit")
      return (
        <PanelSection title={`Edit ${p.local_id}`}>
          <PropositionForm code={code} claim={claim.local_id} elements={claim.elements} parties={parties} proposition={p}
            onDone={done} />
        </PanelSection>
      );
    if (mode.kind === "add-position")
      return (
        <PanelSection title={`Position on ${p.local_id}`}>
          <PositionForm code={code} localId={p.local_id} parties={parties} paragraphs={claim.pleaded} onDone={done} />
        </PanelSection>
      );
    return <PropositionView code={code} claim={claim} link={link} setMode={setMode} onSelect={onSelect} />;
  }
  return <ClaimView code={code} claim={claim} setMode={setMode} />;
}

function ClaimView({ code, claim, setMode }: { code: string; claim: MatrixClaim; setMode: (m: Mode) => void }) {
  return (
    <>
      <PanelSection title={`${claim.local_id} · allegation`}>
        <div className="an-pad">
          <div>{claim.title}</div>
          {claimSidesText(claim, (p) => p.short_name || p.name) && (
            <div className="cl-meta">{claimSidesText(claim, (p) => p.short_name || p.name)}</div>
          )}
          <div className="an-actions">
            <TextAction icon={<PlusOutlined />} onClick={() => setMode({ kind: "add-element", parentId: null })}>
              Add element
            </TextAction>
            <TextAction icon={<PlusOutlined />} onClick={() => setMode({ kind: "add-proposition", elementId: null })}>
              Add proposition
            </TextAction>
            <Link to={`/c/${code}/claims/${encodeURIComponent(claim.local_id)}`}>Open worksheet</Link>
          </div>
        </div>
      </PanelSection>
      <ReasoningSteps code={code} claim={claim.local_id} steps={stepsOf(claim)} />
      <PanelSection title="How to read the matrix">
        <p className="an-pad an-note">
          Each row lists what is recorded, not what is proved. Supporting and contrary columns are counted separately as uses
          and distinct originals: a copy of the same document is not new corroboration. An empty Supporting column is a
          coverage gap, not a finding that the proposition is false. Select a passage to open it at its page, with this
          proceeding's binder location.
        </p>
      </PanelSection>
    </>
  );
}

function ElementView({ code, claim, elementId, setMode, onSelect }: {
  code: string; claim: MatrixClaim; elementId: number; setMode: (m: Mode) => void; onSelect: (s: Selection) => void;
}) {
  const e = claim.elements.find((x) => x.id === elementId)!;
  const src = useSourceParams();
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [citing, setCiting] = useState(false);
  const remove = useMutation({
    mutationFn: () => apiDelete(`proceedings/${code}/analysis/elements/${e.id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["matrix", code] });
      onSelect({ kind: "claim" });
    },
    onError: (err: Error) => message.error(err.message),
  });
  const removePin = useMutation({
    mutationFn: (id: number) => apiDelete(`proceedings/${code}/pinpoint-uses/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["matrix", code] }),
  });
  return (
    <>
      <PanelSection title="Element">
        <div className="an-pad">
          <div className="an-title">{e.label}</div>
          {e.description && <p className="an-note">{e.description}</p>}
          <PropertyList labelWidth={92}>
            <Prop label="Review">{e.review_status === "reviewed" ? "Reviewed" : e.review_status === "rejected" ? "Rejected" : "Not yet reviewed"}</Prop>
            <Prop label="Jurisdiction">{e.jurisdiction || null}</Prop>
            <Prop label="Stage">{e.stage || null}</Prop>
            <Prop label="Burden">{e.burden_party ? e.burden_party.short_name || e.burden_party.name : null}</Prop>
            <Prop label="Source">{e.template_source || "Your own checklist"}</Prop>
          </PropertyList>
          <div className="an-actions">
            <TextAction icon={<EditOutlined />} onClick={() => setMode({ kind: "edit" })}>Edit</TextAction>
            <TextAction icon={<PlusOutlined />} onClick={() => setMode({ kind: "add-proposition", elementId: e.id })}>
              Add proposition
            </TextAction>
            <TextAction icon={<PlusOutlined />} onClick={() => setMode({ kind: "add-element", parentId: e.id })}>
              Sub-element
            </TextAction>
            <TextAction icon={<PlusOutlined />} onClick={() => setCiting(true)}>Cite authority</TextAction>
            <Popconfirm title="Remove this element?" description="Its links to propositions are removed; the propositions stay."
              okText="Remove" onConfirm={() => remove.mutate()}>
              <TextAction icon={<DeleteOutlined />}>Remove</TextAction>
            </Popconfirm>
          </div>
        </div>
      </PanelSection>
      <ReasoningSteps code={code} claim={claim.local_id} steps={stepsOf(e)} />
      <PanelSection title="Authority" count={e.authorities.length}>
        {e.authorities.length === 0 ? (
          <div className="an-pad an-none">No pinpoint cited for this element.</div>
        ) : (
          e.authorities.map((u) => (
            <AuthorityUseRow key={u.id} code={code} use={u}
              onOpenSource={(label, v, page, anchor) => src.open({ label, v, page, anchor })}
              onRemove={(id) => removePin.mutate(id)} />
          ))
        )}
      </PanelSection>
      {citing && (
        <CiteAuthorityModal code={code} open={citing} onClose={() => setCiting(false)}
          target={{ claim: claim.local_id, elementId: e.id, elementLabel: e.label }} />
      )}
    </>
  );
}

function PropositionView({ code, claim, link, setMode, onSelect }: {
  code: string; claim: MatrixClaim; link: LinkRow; setMode: (m: Mode) => void; onSelect: (s: Selection) => void;
}) {
  const p = link.proposition;
  const qc = useQueryClient();
  const [task, setTask] = useState(false);
  const invalidate = () => qc.invalidateQueries({ queryKey: ["matrix", code] });
  const acts = usePropositionActions(code, onSelect);
  const removePosition = useMutation({
    mutationFn: (id: number) => apiDelete(`proceedings/${code}/analysis/proposition-positions/${id}`),
    onSuccess: invalidate,
  });
  const uses = p.counts.supports.uses + p.counts.contradicts.uses + p.counts.context.uses;
  return (
    <>
      <PanelSection title={`Proposition ${p.local_id}`}>
        <div className="an-pad">
          <div className="an-title">{p.text}</div>
          {p.original_text && p.original_text !== p.text && (
            <div className="quote cl-q" aria-label="Original wording">{p.original_text}</div>
          )}
          <PropertyList labelWidth={92}>
            <Prop label="Asserted by">{p.advanced_by ? p.advanced_by.short_name || p.advanced_by.name : "Neutral"}</Prop>
            <Prop label="Dispute">{p.dispute_label}</Prop>
            <Prop label="Review">{p.review_status === "reviewed" ? "Reviewed" : p.review_status === "rejected" ? "Rejected" : "Not yet reviewed"}</Prop>
            <Prop label="Role here">
              <Select size="small" aria-label="Role" value={link.role} options={ROLE_OPTIONS} style={{ width: 140 }}
                onChange={(r: LinkRole) => acts.setRole(link, r)} />
            </Prop>
            {link.reasoning && <Prop label="Why">{link.reasoning}</Prop>}
            <Prop label="Event">{p.event ? `${p.event.date_label}: ${p.event.description}` : null}</Prop>
            {p.notes && <Prop label="Notes">{p.notes}</Prop>}
          </PropertyList>
          <div className="an-actions">
            <TextAction icon={<EditOutlined />} onClick={() => setMode({ kind: "edit" })}>Edit</TextAction>
            <TextAction icon={<PlusOutlined />} onClick={() => setMode({ kind: "add-position" })}>Position</TextAction>
            <TextAction icon={<CheckSquareOutlined />} onClick={() => setTask(true)}>Task</TextAction>
            <Popconfirm title={`Unlink ${p.local_id} from here?`} description="The proposition and its sources stay."
              okText="Unlink" onConfirm={() => acts.unlink(link)}>
              <TextAction>Unlink</TextAction>
            </Popconfirm>
            <Popconfirm title={`Delete ${p.local_id}?`}
              description={uses ? "Remove its linked passages first." : "It is removed from every allegation."}
              okText="Delete" onConfirm={() => acts.remove(p.local_id)}>
              <TextAction icon={<DeleteOutlined />}>Delete</TextAction>
            </Popconfirm>
          </div>
        </div>
      </PanelSection>
      <PanelSection title="Positions" count={p.positions.length}>
        <div className="an-pad an-stack">
          {p.positions.length === 0 && <span className="an-none">No party's position recorded.</span>}
          {p.positions.map((pos) => (
            <div key={pos.id} className="an-position">
              <StanceDot stance={pos.stance} party={pos.party.short_name || pos.party.name} />
              {pos.paragraph && <span className="cl-meta"> {pos.paragraph.version_title} ¶ {pos.paragraph.label}</span>}
              {pos.source_hidden && <span className="cl-meta"> source not available here</span>}
              <Popconfirm title="Remove this position?" okText="Remove" onConfirm={() => removePosition.mutate(pos.id)}>
                <TextAction icon={<DeleteOutlined />} aria-label="Remove position" />
              </Popconfirm>
              {pos.summary && <div className="cl-note">{pos.summary}</div>}
            </div>
          ))}
        </div>
      </PanelSection>
      <PanelSection title="Sources">
        <p className="an-pad an-note">
          {uses} linked passage{uses === 1 ? "" : "s"}. To add one, open a source, select the passage, choose <b>Link</b>,
          and pick <span className="mono">{p.local_id}</span> under Propositions.
        </p>
      </PanelSection>
      <TurnIntoTaskModal
        code={code}
        open={task}
        onClose={() => setTask(false)}
        defaults={{
          title: `Follow up ${p.local_id}: ${p.text.slice(0, 80)}`,
          description: p.gaps.map((g) => `- ${g.message}`).join("\n"),
          source_kind: "analysis",
          source_label: `${claim.local_id} · ${p.local_id}`,
          source_url: `/c/${code}/analysis/matrix?claim=${encodeURIComponent(claim.local_id)}&proposition=${encodeURIComponent(p.local_id)}`,
          claim_local_id: claim.local_id,
        }}
      />
    </>
  );
}

/** A reasoning step concluding on an element or allegation (issue matrix `inferences`). Optional until the server
 *  sends it. */
interface StepRef {
  local_id: string;
  reasoning: string;
  review_status: string;
  flags: ({ code?: string; text?: string } | string)[];
}

const stepsOf = (row: object): StepRef[] => (row as { inferences?: StepRef[] }).inferences ?? [];

const STEP_REVIEW: Record<string, string> = { proposed: "Proposed", reviewed: "Reviewed", rejected: "Rejected" };

function ReasoningSteps({ code, claim, steps }: { code: string; claim: string; steps: StepRef[] }) {
  return (
    <PanelSection title="Reasoning steps" count={steps.length}>
      <div className="an-pad an-stack">
        {steps.length === 0 && <span className="an-none">No reasoning step concludes here yet.</span>}
        {steps.map((s) => (
          <div key={s.local_id} className="an-position">
            <Link to={analysisHref(code, "proof", { claim, inference: s.local_id })}>
              <span className="an-id">{s.local_id}</span>
            </Link>{" "}
            <span className="cl-meta">{STEP_REVIEW[s.review_status] ?? s.review_status}</span>
            <div>{s.reasoning}</div>
            {s.flags.map((f, i) => (
              <div key={i} className="an-note">
                Review prompt: {typeof f === "string" ? f : (f.text ?? f.code)}
              </div>
            ))}
          </div>
        ))}
        <Link to={analysisHref(code, "proof", { claim })}>Open the proof map</Link>
        <p className="an-note">A reasoning step is someone's position, not a finding.</p>
      </div>
    </PanelSection>
  );
}
