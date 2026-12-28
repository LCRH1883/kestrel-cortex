import { DeleteOutlined, EditOutlined, FileSearchOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useMutation } from "@tanstack/react-query";
import { Button, Input, Popconfirm } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ListRow, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { TextAction } from "../../../claims/ui";
import { WriteError } from "../forms/common";
import { ReviewControl } from "../forms/StepForms";
import { MADE_BY_COURT } from "../nodes/words";
import type { ProofEdge, ProofInspectorProps, ProofNode } from "../types";
import { courtApi, type BasisRow, type CourtLinkPath, type RulingLinkRow } from "./api";
import type { CourtMode } from "./connect";
import { useCourtRecords } from "./forms";

interface Ctx {
  code: string;
  nodes: Map<string, ProofNode>;
  setMode: (m: CourtMode) => void;
  onSelect: (id: string | null) => void;
  onOpenSource: ProofInspectorProps["onOpenSource"];
  afterWrite: () => void;
}

/** One link: what it points at, its note, its review state, and remove. Only the link changes here. */
function LinkRow({ ctx, path, row, title }: { ctx: Ctx; path: CourtLinkPath; row: BasisRow | RulingLinkRow; title?: string }) {
  const { code } = ctx;
  const [note, setNote] = useState<string | null>(null);
  const update = useMutation({
    mutationFn: (body: { note?: string; review_status?: BasisRow["review_status"] }) =>
      courtApi.update(code, path, row.id, { revision: row.revision, ...body }),
    onSuccess: () => {
      setNote(null);
      ctx.afterWrite();
    },
  });
  const remove = useMutation({ mutationFn: () => courtApi.remove(code, path, row.id), onSuccess: ctx.afterWrite });
  const target = `${row.target.kind}:${row.target.id}`;
  return (
    <div className="pfi-group-view" role="group" aria-label={`Link to ${row.target.label}`}>
      {title && <div className="cl-meta">{title}</div>}
      <div className="pfi-source-head">
        {ctx.nodes.has(target)
          ? <button type="button" className="cl-act pfi-grow pfi-left" onClick={() => ctx.onSelect(target)}>{row.target.label}</button>
          : <span className="pfi-grow">{row.target.label}</span>}
      </div>
      {note === null ? row.note && <div className="an-note">{row.note}</div> : (
        <>
          <Input.TextArea size="small" aria-label="Note on this link" autoFocus autoSize={{ minRows: 1, maxRows: 6 }} maxLength={5000}
            value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="pfi-buttons">
            <Button size="small" onClick={() => setNote(null)}>Cancel</Button>
            <Button size="small" type="primary" loading={update.isPending} onClick={() => update.mutate({ note })}>Save note</Button>
          </div>
        </>
      )}
      <ReviewControl status={row.review_status} what="link" pending={update.isPending} error={update.error}
        onReload={() => {
          update.reset();
          ctx.afterWrite();
        }}
        onSet={(review_status) => update.mutate({ review_status })} />
      <div className="pfi-row-actions">
        {note === null && <TextAction icon={<EditOutlined />} onClick={() => setNote(row.note)}>{row.note ? "Edit note" : "Add note"}</TextAction>}
        <Popconfirm title="Remove this link?" description="The records it joins stay as they are." okText="Remove" onConfirm={() => remove.mutate()}>
          <TextAction icon={<DeleteOutlined />}>Remove link</TextAction>
        </Popconfirm>
      </div>
      <WriteError error={remove.error} />
    </div>
  );
}

const Loading = ({ error }: { error: unknown }) => (
  <div className="an-pad an-note">{error ? <WriteError error={error} /> : "Loading…"}</div>
);

/** Relief sought: the result, how the amount is worked out, and its claims, legal and factual basis, each apart. */
export function ReliefView({ ctx, node }: { ctx: Ctx; node: ProofNode }) {
  const records = useCourtRecords(ctx.code);
  const r = records.data?.relief.find((x) => x.id === node.record.id);
  const add = (
    <TextAction icon={<PlusOutlined />} onClick={() => ctx.setMode({ kind: "relief-link", relief: node.record.local_id ?? undefined })}>
      Add a link
    </TextAction>
  );
  if (!r) return <Loading error={records.error} />;
  const bases = (kind: BasisRow["kind"]) => r.bases.filter((b) => b.kind === kind);
  return (
    <>
      <PanelSection title="Relief sought">
        <div className="an-pad">
          <div className="an-title"><span className="id">{r.local_id}</span> · {r.kind_label}</div>
          <div className="pfi-reasoning">{r.wording}</div>
          <PropertyList labelWidth={104}>
            {r.amount && <Prop label="Amount"><span className="num">{r.amount}</span></Prop>}
            <Prop label="Outcome">{r.status}</Prop>
            <Prop label="Record">{node.href && <Link to={node.href}>Open the relief record</Link>}</Prop>
          </PropertyList>
          <p className="an-note">What a party asks for. Its outcome here is your own mark; link the court's ruling to show what was decided.</p>
          <div className="an-actions">
            <TextAction icon={<PlusOutlined />} onClick={() => ctx.setMode({ kind: "ruling-link", target: `relief:${r.id}` })}>
              Link a court ruling
            </TextAction>
          </div>
        </div>
      </PanelSection>
      <PanelSection title="How the amount is worked out">
        <div className="an-pad pfi-reasoning">{r.calculation || <span className="an-none">Nothing recorded.</span>}</div>
      </PanelSection>
      <PanelSection title="Claims" count={r.claims.length} extra={add}>
        {r.claims.length === 0 && <div className="an-pad an-none">General relief: not tied to one claim.</div>}
        {r.claims.map((c) => (
          <ListRow key={c.id} title={c.local_id} secondary={c.title}
            onClick={ctx.nodes.has(`claim:${c.id}`) ? () => ctx.onSelect(`claim:${c.id}`) : undefined} />
        ))}
      </PanelSection>
      {(["legal", "factual"] as const).map((kind) => (
        <PanelSection key={kind} title={kind === "legal" ? "Legal basis" : "Factual basis"} count={bases(kind).length} extra={add}>
          <div className="an-pad">
            {bases(kind).length === 0 && (
              <span className="an-none">{kind === "legal" ? "No legal element linked." : "No factual proposition linked."}</span>
            )}
            {bases(kind).map((b) => <LinkRow key={b.id} ctx={ctx} path="relief-bases" row={b} />)}
          </div>
        </PanelSection>
      ))}
    </>
  );
}

/** What the court decided: its words, where it wrote them, scope and context. No review state, and nothing to edit here. */
export function RulingView({ ctx, node }: { ctx: Ctx; node: ProofNode }) {
  const records = useCourtRecords(ctx.code);
  const r = records.data?.rulings.find((x) => x.id === node.record.id);
  if (!r) return <Loading error={records.error} />;
  return (
    <>
      <PanelSection title={MADE_BY_COURT}>
        <div className="an-pad">
          <div className="an-title">{r.kind_label}</div>
          <blockquote className="pfi-quote">{r.exact_text}</blockquote>
          <PropertyList labelWidth={104}>
            <Prop label="Where">{r.where}</Prop>
            <Prop label="Scope">{r.scope}</Prop>
            <Prop label="Context">{r.context}</Prop>
            <Prop label="Record">{node.href && <Link to={node.href}>Open the ruling's record</Link>}</Prop>
          </PropertyList>
          <div className="an-actions">
            {node.source && (
              <TextAction icon={<FileSearchOutlined />} onClick={() => ctx.onOpenSource(node.source!)}>
                {node.source.page ? "Open the order at this page" : "Open the order"}
              </TextAction>
            )}
          </div>
          {!node.source && <p className="an-note">The order or reasons has no digital file here. See the paper copy.</p>}
        </div>
      </PanelSection>
      <PanelSection title="Linked in this app" count={r.links.length}
        extra={<TextAction icon={<PlusOutlined />} onClick={() => ctx.setMode({ kind: "ruling-link", term: r.id })}>Add a link</TextAction>}>
        <div className="an-pad">
          <p className="an-note">These links were made by people using the app, not by the court.</p>
          {r.links.map((l) => <LinkRow key={l.id} ctx={ctx} path="ruling-links" row={l} />)}
        </div>
      </PanelSection>
    </>
  );
}

/** Review, note and remove for a selected relief-basis or ruling line. A claim's line is changed on the relief record. */
export function CourtEdgeSection({ ctx, edge }: { ctx: Ctx; edge: ProofEdge }) {
  const records = useCourtRecords(ctx.code);
  if (edge.kind === "RELIEF_CLAIM") {
    const relief = ctx.nodes.get(edge.target);
    return relief?.href ? (
      <PanelSection title="This link">
        <div className="an-pad"><Link to={relief.href}>Change its claims on the relief record</Link></div>
      </PanelSection>
    ) : null;
  }
  const path: CourtLinkPath = edge.kind === "RULING_ON" ? "ruling-links" : "relief-bases";
  const rows: (BasisRow | RulingLinkRow)[] = edge.kind === "RULING_ON"
    ? (records.data?.rulings.flatMap((r) => r.links) ?? [])
    : (records.data?.relief.flatMap((r) => r.bases) ?? []);
  const row = rows.find((x) => x.id === edge.record.id);
  return (
    <PanelSection title="This link">
      <div className="an-pad">{row ? <LinkRow ctx={ctx} path={path} row={row} /> : <Loading error={records.error} />}</div>
    </PanelSection>
  );
}
