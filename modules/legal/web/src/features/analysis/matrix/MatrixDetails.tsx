import { passageText } from "@caseorg/viewers/pdf/cite";
import { CheckSquareOutlined, DeleteOutlined, EditOutlined, PartitionOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Popconfirm, Select } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { TurnIntoTaskModal } from "@caseorg/core-web/features/tasks/TurnIntoTaskModal";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, readerUrl } from "@caseorg/ui/links/urls";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import { CiteAuthorityModal } from "../../authorities/CiteAuthorityModal";
import { AuthorityUseRow } from "../../claims/AuthorityUseRow";
import { apiDelete, type UseWithPaper } from "../../claims/legalApi";
import { PaperLine, TextAction } from "../../claims/ui";
import { ROLE_OPTIONS, type Direction, type ElementRow, type Gap, type LinkRole, type LinkRow, type MatrixClaim } from "../api";
import { analysisHref } from "../selection";
import type { Mode } from "./Inspector";
import type { Selection } from "./IssueMatrix";
import { ClaimPositions, Says } from "./matrixCells";
import { stepsOf, type StepRef } from "./matrixFind";
import { countLine } from "./matrixWords";
import { useMatrixRowMenu } from "./useMatrixRowMenu";

interface ViewProps {
  code: string;
  claim: MatrixClaim;
  onSelect: (s: Selection) => void;
  ask: (s: Selection, mode: Mode) => void;
}

const REVIEW: Record<string, string> = { reviewed: "Reviewed", rejected: "Rejected" };
const reviewWord = (s: string) => REVIEW[s] ?? "Not yet reviewed";
const matrixHref = (code: string, claim: string, extra: string) =>
  `/c/${code}/analysis/matrix?claim=${encodeURIComponent(claim)}${extra}`;

/** Everything recorded as missing on this row, in full. */
function GapNote({ gaps, children }: { gaps: Gap[]; children?: React.ReactNode }) {
  if (!gaps.length) return null;
  return (
    <div className="cl-gap mx-note">
      <span className="dot m-warn" aria-hidden />
      <div>
        {gaps.map((g) => <div key={g.code}>{g.message}</div>)}
        {children}
      </div>
    </div>
  );
}

const DIRECTIONS: [Direction, string][] = [["supports", "Supports"], ["contradicts", "Contradicts"], ["context", "Context"]];

/** The exact words behind a row, by direction. The label opens the passage beside the matrix. */
function Passages({ code, of }: { code: string; of: Pick<MatrixClaim, "evidence" | "counts"> }) {
  const src = useSourceParams();
  const open = (u: UseWithPaper) => src.open({ label: u.label, v: u.version, page: u.page_start ?? 1, anchor: u.anchor_id });
  return DIRECTIONS.filter(([dir]) => of.evidence[dir].length).map(([dir, title]) => (
    <PanelSection key={dir} title={title} count={of.evidence[dir].length}>
      <div className="an-pad an-stack">
        {of.evidence[dir].map((u) => (
          <div key={u.id}>
            {passageText(u) && <div className="quote mx-quote">“{passageText(u)}”</div>}
            <div className="mx-passage">
              <span className={`mx-count use--${dir}`}><span className="mx-mark" aria-hidden /></span>
              <RefLink to={readerUrl(code, u.label, u.version, u.page_start, { anchor: u.anchor_id })} title="Open beside the matrix"
                onClick={(e) => {
                  if (e.metaKey || e.ctrlKey || e.shiftKey) return;
                  e.preventDefault();
                  open(u);
                }}>
                <span className="id">{u.label}</span> {(u.locator_label ?? (u.page_start ? `p. ${u.page_start}` : "")).replace(/^PDF /, "")}
              </RefLink>
              {u.review_status === "draft" && <span className="cl-meta">draft</span>}
            </div>
            {u.explanation && <div className="cl-meta">{u.explanation}</div>}
            {!!u.paper?.length && <PaperLine code={code} paper={u.paper} />}
          </div>
        ))}
        <div className="cl-meta" title="A copy is not new corroboration: identical files and reviewed origin groups count once.">
          {countLine(of.counts[dir])}
        </div>
      </div>
    </PanelSection>
  ));
}

export function ClaimView({ code, claim, onSelect, ask }: ViewProps) {
  const { itemsFor, dialog } = useMatrixRowMenu(code, claim, onSelect, ask);
  const sel: Selection = { kind: "claim" };
  return (
    <>
      {dialog}
      <ItemHead
        label={<RefLink to={claimUrl(code, claim.local_id)}><span className="id">{claim.local_id}</span></RefLink>}
        meta="Claim"
        title={claim.title}
        actions={
          <>
            <Button icon={<PlusOutlined />} onClick={() => ask(sel, { kind: "add-element", parentId: null })}>Add element</Button>
            <MoreMenu label={`More actions for ${claim.local_id}`} items={itemsFor(sel)} />
          </>
        }
      >
        <GapNote gaps={claim.gaps} />
      </ItemHead>
      <PanelSection title="What each side says">
        <div className="an-pad"><ClaimPositions code={code} pleaded={claim.register_pleaded} positions={claim.positions} /></div>
      </PanelSection>
      <Passages code={code} of={claim} />
      <Law code={code} uses={claim.authorities} empty="No authority cited for the claim itself." />
      <ReasoningSteps code={code} claim={claim.local_id} steps={stepsOf(claim)} />
    </>
  );
}

function Law({ code, uses, empty, onCite }: { code: string; uses: ElementRow["authorities"]; empty: string; onCite?: () => void }) {
  const src = useSourceParams();
  const qc = useQueryClient();
  const removePin = useMutation({
    mutationFn: (id: number) => apiDelete(`proceedings/${code}/pinpoint-uses/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["matrix", code] }),
  });
  return (
    <PanelSection title="Law" count={uses.length || undefined}
      extra={onCite && <TextAction className="cl-link" onClick={onCite}>Cite authority</TextAction>}>
      {uses.length === 0 ? <div className="an-pad an-none">{empty}</div> : uses.map((u) => (
        <AuthorityUseRow key={u.id} code={code} use={u}
          onOpenSource={(label, v, page, anchor) => src.open({ label, v, page, anchor })}
          onRemove={(id) => removePin.mutate(id)} />
      ))}
    </PanelSection>
  );
}

export function ElementView({ code, claim, element: e, onSelect, ask }: ViewProps & { element: ElementRow }) {
  const qc = useQueryClient();
  const kit = useMatrixRowMenu(code, claim, onSelect, ask);
  const { message, modal } = AntApp.useApp();
  const [citing, setCiting] = useState(false);
  const sel: Selection = { kind: "element", id: e.id };
  const remove = useMutation({
    mutationFn: () => apiDelete(`proceedings/${code}/analysis/elements/${e.id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["matrix", code] });
      onSelect({ kind: "claim" });
    },
    onError: (err: Error) => message.error(err.message),
  });
  return (
    <>
      {kit.dialog}
      <ItemHead
        label={<RefLink to={claimUrl(code, claim.local_id)}><span className="id">{claim.local_id}</span></RefLink>}
        meta="What has to be shown"
        title={e.label}
        actions={
          <>
            <Button icon={<PlusOutlined />} onClick={() => ask(sel, { kind: "add-proposition", elementId: e.id })}>Add here</Button>
            <Button icon={<EditOutlined />} onClick={() => ask(sel, { kind: "edit" })}>Edit</Button>
            <MoreMenu label="More actions for this element" items={[
              ...kit.itemsFor(sel),
              { type: "divider" },
              {
                key: "remove", label: "Remove…", icon: <DeleteOutlined />, danger: true,
                onSelect: () => modal.confirm({
                  title: "Remove this element?", content: "Its links to propositions are removed; the propositions stay.",
                  okText: "Remove", okButtonProps: { danger: true }, onOk: () => remove.mutate(),
                }),
              },
            ]} />
          </>
        }
      >
        {e.description && <p className="an-note">{e.description}</p>}
        <GapNote gaps={e.gaps} />
        <PropertyList labelWidth={92}>
          <Prop label="Review">{reviewWord(e.review_status)}</Prop>
          <Prop label="Jurisdiction">{e.jurisdiction || null}</Prop>
          <Prop label="Stage">{e.stage || null}</Prop>
          <Prop label="Burden">{e.burden_party ? e.burden_party.short_name || e.burden_party.name : null}</Prop>
          <Prop label="Source">{e.template_source || "Your own checklist"}</Prop>
        </PropertyList>
      </ItemHead>
      <ReasoningSteps code={code} claim={claim.local_id} steps={stepsOf(e)} />
      <Law code={code} uses={e.authorities} empty="No pinpoint cited for this element." onCite={() => setCiting(true)} />
      {citing && (
        <CiteAuthorityModal code={code} open={citing} onClose={() => setCiting(false)}
          target={{ claim: claim.local_id, elementId: e.id, elementLabel: e.label }} />
      )}
    </>
  );
}

export function PropositionView({ code, claim, link, onSelect, ask }: ViewProps & { link: LinkRow }) {
  const p = link.proposition;
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [task, setTask] = useState(false);
  const { itemsFor, dialog, acts } = useMatrixRowMenu(code, claim, onSelect, ask);
  const sel: Selection = { kind: "proposition", localId: p.local_id };
  const removePosition = useMutation({
    mutationFn: (id: number) => apiDelete(`proceedings/${code}/analysis/proposition-positions/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["matrix", code] }),
  });
  const here = matrixHref(code, claim.local_id, `&proposition=${encodeURIComponent(p.local_id)}`);
  return (
    <>
      {dialog}
      <ItemHead
        label={<RefLink to={here}><span className="id">{p.local_id}</span></RefLink>}
        meta="Proposition"
        title={p.text}
        actions={
          <>
            <Button icon={<PartitionOutlined />}
              onClick={() => navigate(`${analysisHref(code, "proof", { claim: claim.local_id })}&sel=prop:${p.id}`)}>
              Proof map
            </Button>
            <Button icon={<CheckSquareOutlined />} onClick={() => setTask(true)}>Task</Button>
            <MoreMenu label={`More actions for ${p.local_id}`} items={itemsFor(sel)} />
          </>
        }
      >
        <GapNote gaps={p.gaps} />
      </ItemHead>
      <PanelSection title="What each side says"
        extra={<TextAction className="cl-link" onClick={() => ask(sel, { kind: "add-position" })}>Add position</TextAction>}>
        <div className="an-pad an-stack">
          {p.positions.length === 0 && <span className="an-none">No party's position recorded.</span>}
          {p.positions.map((pos) => (
            <div key={pos.id} className="mx-position">
              <Says stance={pos.stance} party={pos.party.short_name || pos.party.name} />
              <Popconfirm title="Remove this position?" okText="Remove" onConfirm={() => removePosition.mutate(pos.id)}>
                <TextAction icon={<DeleteOutlined />} aria-label="Remove position" title="Remove position" />
              </Popconfirm>
              {(pos.paragraph || pos.source_hidden || pos.summary) && (
                <div className="cl-meta mx-ref">
                  {pos.summary && <div>{pos.summary}</div>}
                  {pos.paragraph && <div>{pos.paragraph.version_title} ¶ {pos.paragraph.label}</div>}
                  {pos.source_hidden && <div>Source not available here</div>}
                </div>
              )}
            </div>
          ))}
        </div>
      </PanelSection>
      <Passages code={code} of={p} />
      <PanelSection title="Details">
        <div className="an-pad">
          <PropertyList labelWidth={92}>
            <Prop label="Asserted by">{p.advanced_by ? p.advanced_by.short_name || p.advanced_by.name : "Neutral"}</Prop>
            <Prop label="Dispute">{p.dispute_label}</Prop>
            <Prop label="Review">{reviewWord(p.review_status)}</Prop>
            <Prop label="Role here">
              <Select size="small" className="mx-role" aria-label="Role" value={link.role} options={ROLE_OPTIONS}
                onChange={(r: LinkRole) => acts.setRole(link, r)} />
            </Prop>
            {link.reasoning && <Prop label="Why">{link.reasoning}</Prop>}
            {p.paragraph && <Prop label="Pleaded at">{p.paragraph.version_title} ¶ {p.paragraph.label}</Prop>}
            <Prop label="Event">{p.event ? `${p.event.date_label}: ${p.event.description}` : null}</Prop>
            {p.original_text && p.original_text !== p.text && (
              <Prop label="Original wording"><span className="quote">{p.original_text}</span></Prop>
            )}
            {p.notes && <Prop label="Notes">{p.notes}</Prop>}
          </PropertyList>
          <p className="an-note">
            To link a passage, open its source, select the words, choose <b>Link</b> and pick {p.local_id}.
          </p>
        </div>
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
          source_url: here,
          claim_local_id: claim.local_id,
        }}
      />
    </>
  );
}

const STEP_REVIEW: Record<string, string> = { proposed: "Proposed", reviewed: "Reviewed", rejected: "Rejected" };

function ReasoningSteps({ code, claim, steps }: { code: string; claim: string; steps: StepRef[] }) {
  return (
    <PanelSection title="Reasoning steps" count={steps.length || undefined}>
      <div className="an-pad an-stack">
        {steps.length === 0 && <span className="an-none">No reasoning step concludes here yet.</span>}
        {steps.map((s) => (
          <div key={s.local_id}>
            <RefLink to={analysisHref(code, "proof", { claim, inference: s.local_id })}>
              <span className="id">{s.local_id}</span>
            </RefLink>{" "}
            <span className="cl-meta">{STEP_REVIEW[s.review_status] ?? s.review_status}</span>
            <div>{s.reasoning}</div>
            {s.flags.map((f, i) => (
              <div key={i} className="mx-gap">
                <span className="dot m-warn" aria-hidden /> {typeof f === "string" ? f : (f.text ?? f.code)}
              </div>
            ))}
          </div>
        ))}
        <RefLink to={analysisHref(code, "proof", { claim })}>Open the proof map</RefLink>
      </div>
    </PanelSection>
  );
}
