import { CheckOutlined, CloseOutlined, EditOutlined, OrderedListOutlined } from "@caseorg/ui/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, App, Button, Input, Select } from "antd";
import { useState, type ReactNode } from "react";
import { api, ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { draftUrl, readerUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate, formatDateTime } from "@caseorg/ui/time/zoneTime";
import { DIRECTIONS } from "@caseorg/viewers/pdf/types";
import { agentRunsUrl } from "./aiLinks";
import { AiMark } from "./AiMark";
import { LeftOutAll } from "./LeftOutAll";
import { MarkedText } from "./MarkedText";
import { binderOrderView } from "./binderOrder";
import { createdRecordUrl } from "./createdRecordLink";
import { editFields, payloadFrom, type EditField } from "./decisionEdit";
import { createdRecordText, draftEditsView, proposalStateWords } from "./decisionWords";
import { listOrderView } from "./listOrder";
import { personNotePayload, personNoteView } from "./personNote";
import { addedRows, fieldLabel } from "./proposalFields";
import { translationView } from "./documentTranslations";
import { CheckedQuote } from "./QuoteCheckChip";
import type { Proposal } from "./types";
import "./aiQuickDecision.css";

/** Passages are decided in their own panel; re-exported so callers keep one import. */
export { PassageDecision } from "./PassageDecision";

const errorText = (e: unknown) => (e instanceof ApiError ? e.message : e instanceof Error ? e.message : String(e));

/** A date the way the app writes dates; anything else as it is. */
const shownText = (text: string) => (/^\d{4}-\d{2}-\d{2}$/.test(text) ? formatDate(text, text) : text);

/** For a kind whose other fields are not shown for editing, they go along as they were. */
function withFixedFields(p: Proposal, edited: Record<string, unknown>) {
  if (p.kind !== "requirement") return edited;
  const { party_id: _chosen, ...fixed } = p.payload; // the id only counts while its name was not changed
  return { ...fixed, ...edited };
}

const STATE_TONE: Record<string, "ok" | "bad" | "warn"> = { accepted: "ok", rejected: "bad", expired: "warn" };

/** Accept or reject one AI proposal, as it stands or after "Edit first" (its title and fields, here).
 * `byRule` says a rule of the app made it, not an AI model. `hint` may add a line above the buttons; what it passes to `setField` is filled in under "Edit first". */
export function AiProposalDecision({ code, p, onDone, byRule, hint }: {
  code: string; p: Proposal; onDone: () => void; byRule?: boolean; hint?: (setField: (key: string, text: string) => void) => ReactNode;
}) {
  const { message } = App.useApp();
  const [note, setNote] = useState("");
  // Why a person matters: words the user already wrote are shown, and accepting adds to them.
  const personNote = p.kind === "person_note" ? personNoteView(p.payload) : null;
  // A translation stays with its document, page and language: only its wording can be edited.
  // Something a document requires stays with its words and page: who must do it and the date can be corrected here.
  const fieldsToEdit = () => editFields(p.payload)
    .filter((f) => p.kind !== "requirement" || f.key === "party_name" || f.key === "due_date")
    .filter((f) => !personNote || f.key === "why")
    .filter((f) => p.kind !== "list_order" && (p.kind !== "translation" || f.key === "text"));
  // "Edit first": the title and each field as a text box; accepting sends the edited values.
  const [editingState, setEditing] = useState<{ title: string; fields: EditField[] } | null>(null);
  const editing = p.accept_blocked ? null : editingState;
  const edited = editing ? payloadFrom(editing.fields, p.payload, fieldLabel) : null;
  const done = () => onDone();
  const setField = (key: string, text: string) => setEditing((now) => {
    const from = now ?? { title: p.title, fields: fieldsToEdit() };
    return { ...from, fields: from.fields.map((f) => (f.key === key ? { ...f, text } : f)) };
  });
  const accept = useMutation({
    mutationFn: () =>
      api<{ created?: { note?: string } }>(`proceedings/${code}/ai/proposals/${p.id}/accept`, {
        method: "POST",
        body: JSON.stringify({
          title: editing ? editing.title.trim() : p.title,
          payload: personNote ? personNotePayload(p.payload, edited?.ok ? edited.value : undefined) : edited?.ok && p.kind !== "list_order" ? withFixedFields(p, edited.value) : p.payload,
          review_notes: note.trim(),
        }),
      }),
    onSuccess: (r) => {
      // e.g. "Added 3 tracked changes to the draft; 1 edit no longer matched its text and was left out."
      if (r?.created?.note) void message.success(r.created.note);
      done();
    },
  });
  const reject = useMutation({
    mutationFn: () =>
      api(`proceedings/${code}/ai/proposals/${p.id}/reject`, {
        method: "POST",
        body: JSON.stringify({ review_notes: note.trim() }),
      }),
    onSuccess: done,
  });
  const open = p.status === "pending";
  const created = createdRecordText(p.created_object_type, p.created_object_id, p.created_summary);
  const createdUrl = createdRecordUrl(code, p.created_object_type, p.created_object_id, p.created_summary);
  const failed = accept.error ?? reject.error;
  const binderOrder = p.kind === "binder_order" ? binderOrderView(p.payload) : null;
  const listOrder = p.kind === "list_order" ? listOrderView(p.payload) : null;
  const translation = p.kind === "translation" ? translationView(p.payload) : null;
  const draftEdits = p.kind === "draft_edits" && !editing ? draftEditsView(p.payload) : null;
  const draftId = p.kind === "draft_edits" ? Number(p.payload?.draft) || 0 : 0;
  return (
    <div className="aqd-detail">
      <ItemHead
        label={byRule ? <span className="chip chip--tag"><OrderedListOutlined aria-hidden /> Rule</span> : <AiMark>AI model</AiMark>}
        meta={`${p.kind_label} · suggested ${formatDate(p.created_at)}`}
        title={editing ? (
          <Input aria-label="Proposal title" value={editing.title} onChange={(e) => setEditing({ ...editing, title: e.target.value })} />
        ) : p.title}
        status={open ? undefined : <StatusChip tone={STATE_TONE[p.status] ?? "neutral"}>{proposalStateWords(p.status)}</StatusChip>}
      />
      {open && p.accept_blocked && <Alert className="aqd-blocked" type="warning" showIcon title={p.accept_blocked} />}
      {p.citations?.length > 0 && (
        <section className="aqd-part">
          <h3 className="aqd-h">The words in the document</h3>
          <ul className="aqd-sources">
            {p.citations.map((c, i) => (
              <li key={i}>
                {c.label ? (
                  <RefLink to={readerUrl(code, c.label, c.version, c.page, { anchor: c.anchor_id })}>
                    {c.label}
                    {c.page ? `, p. ${c.page}` : ""}
                  </RefLink>
                ) : null}
                {c.quote_check ? (
                  <CheckedQuote quote={c.quote} words={c.words} state={c.quote_check} scan={c.scan} aiQuote={c.ai_quote} />
                ) : (
                  c.quote && <blockquote className="aqd-quote">{c.words || c.quote}</blockquote>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      <section className="aqd-part">
      <LeftOutAll code={code} places={p.payload?.left_out ?? p.left_out} records={p.payload?.left_out_text ?? p.left_out_text}
        some={p.payload?.not_read ?? p.some_left_out}
        to={draftId ? { url: draftUrl(code, draftId), label: "Open the draft" } : undefined} />
      <h3 className="aqd-h">{open ? "What accepting adds" : "What it adds"}</h3>
      <PropertyList labelWidth={110}>
        <Prop label="Kind">{p.kind_label}</Prop>
        {editing
          ? editing.fields.map((f, i) => (
              <Prop key={f.key} label={fieldLabel(f.key)}>
                {p.payload?.link_basis && f.key === "role" ? (
                  <Select aria-label="Evidence direction" options={DIRECTIONS} value={f.text}
                    onChange={(text) => setEditing({
                      ...editing, fields: editing.fields.map((x, j) => j === i ? { ...x, text } : x),
                    })} />
                ) : <Input.TextArea
                  aria-label={fieldLabel(f.key)}
                  autoSize={{ minRows: 1, maxRows: f.kind === "json" ? 8 : translation ? 16 : 4 }}
                  className={f.kind === "json" ? "aqd-json" : undefined}
                  value={f.text}
                  onChange={(e) =>
                    setEditing({ ...editing, fields: editing.fields.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)) })
                  }
                />}
              </Prop>
            ))
          : draftEdits
            ? (
                <>
                  <Prop label="Draft">
                    <RefLink to={`/c/${encodeURIComponent(code)}/drafts/${draftEdits.draft}`}>{draftEdits.title}</RefLink>
                  </Prop>
                  {draftEdits.revision && <Prop label="AI read">revision {draftEdits.revision}</Prop>}
                </>
              )
            : binderOrder
              ? binderOrder.binder && (
                <Prop label="Binder">
                  {[binderOrder.binder, binderOrder.edition && `edition ${binderOrder.edition}`].filter(Boolean).join(", ")}
                </Prop>
              )
            : listOrder
              ? <Prop label="List">{listOrder.list}</Prop>
            : translation
              ? (
                <>
                  {translation.label && (
                    <Prop label="Document">
                      <RefLink to={readerUrl(code, translation.label, translation.version, translation.page)}>
                        {[translation.label, translation.document].filter(Boolean).join(" ")}
                      </RefLink>
                    </Prop>
                  )}
                  {translation.name && <Prop label="Into">{translation.name}</Prop>}
                </>
              )
            : addedRows(personNote ? { why: personNote.why } : p.payload, p.title).map((row) => (
              <Prop key={row.key} label={row.label}>
                {shownText(row.text)}
              </Prop>
            ))}
        {open && personNote?.yours && <Prop label="You wrote">{personNote.yours}</Prop>}
        {p.provider_name && <Prop label="Suggested by">{[p.provider_name, p.model_id].filter(Boolean).join(" · ")}</Prop>}
        {p.run_id && (
          <Prop label="Agent run">
            <RefLink to={agentRunsUrl(code, { run: p.run_id })}>{p.run_id}</RefLink>
          </Prop>
        )}
        {!open && p.reviewed_by && (
          <Prop label="Reviewed by">{[p.reviewed_by, formatDateTime(p.reviewed_at)].filter(Boolean).join(" · ")}</Prop>
        )}
        {!open && p.review_notes && <Prop label="Review note">{p.review_notes}</Prop>}
        {p.status === "accepted" && created && (
          <Prop label="Created record">{createdUrl ? <RefLink to={createdUrl}>{created}</RefLink> : created}</Prop>
        )}
      </PropertyList>
      </section>
      {draftEdits && (
        <section className="aqd-part">
          <h3 className="aqd-h">Edits</h3>
          <ol className="aqd-edits">
            {draftEdits.edits.map((e, i) => (
              <li key={i}>
                <span className="aqd-was">Was: <del>{e.find}</del></span>
                <span className="aqd-now">Now: <ins>{e.replace || "(removed)"}</ins></span>
                {e.reason && <span className="aqd-why">{e.reason}</span>}
              </li>
            ))}
          </ol>
        </section>
      )}
      {binderOrder && binderOrder.rows.length > 0 && (
        <section className="aqd-part">
          <h3 className="aqd-h">New order</h3>
          <ol className="aqd-edits">
            {binderOrder.rows.map((r) => (
              <li key={r.id}>
                <span>{r.name}</span>
                <span className="aqd-why">
                  {[binderOrder.volumes > 1 && `Volume ${r.volume}`, r.tab, r.moved].filter(Boolean).join(" · ")}
                </span>
              </li>
            ))}
          </ol>
          {open && (
            <p className="aqd-text">
              Accepting makes a new draft edition. The present edition stays as it is, and printed page numbers move with
              their pages.{binderOrder.checkCovers && " Tab names change, so check the wording on the cover sheets."}
            </p>
          )}
        </section>
      )}
      {listOrder && listOrder.rows.length > 0 && (
        <section className="aqd-part">
          <h3 className="aqd-h">New order</h3>
          <ol className="aqd-edits">
            {listOrder.rows.map((r) => (
              <li key={r.id}>
                <span>{r.name}</span>
                {r.date && <span className="aqd-why">{r.date}</span>}
              </li>
            ))}
          </ol>
          {listOrder.missing > 0 && <p className="aqd-text">{listOrder.missing} more cannot be shown here and are left out.</p>}
          {open && (
            <p className="aqd-text">
              Accepting saves this order as a view of yours, named as the title above. Everything not listed comes after it.
              No record is changed.
            </p>
          )}
        </section>
      )}
      {translation?.text && !editing && (
        <section className="aqd-part">
          <h3 className="aqd-h">Translation</h3>
          <p className="aqd-text" lang={translation.language}>
            <MarkedText text={translation.text} to={readerUrl(code, translation.label, translation.version, translation.page)} />
          </p>
          {open && (
            <p className="aqd-why">Check it against the original. Accepting shows it beside the document in the reader.</p>
          )}
        </section>
      )}
      {p.rationale && (
        <section className="aqd-part">
          <h3 className="aqd-h">Why</h3>
          <p className="aqd-text">{p.rationale}</p>
        </section>
      )}
      {open && hint?.(setField)}
      {open && (
        <div className="ai-decide">
          <Input.TextArea autoSize={{ minRows: 1, maxRows: 5 }} placeholder="Note or reason for rejecting (optional)" aria-label="Note" value={note}
            onChange={(e) => setNote(e.target.value)} />
          <div className="ai-decide-buttons">
            <Button type="primary" icon={<CheckOutlined aria-hidden />} loading={accept.isPending}
              disabled={!!p.accept_blocked || (!!editing && (!edited?.ok || !editing.title.trim()))} onClick={() => accept.mutate()}>
              {personNote?.yours ? "Add to mine" : editing ? "Accept as edited" : "Accept"}
            </Button>
            {editing ? (
              <Button onClick={() => setEditing(null)}>Undo edits</Button>
            ) : !binderOrder && (
              <Button icon={<EditOutlined aria-hidden />} disabled={!!p.accept_blocked} onClick={() => setEditing({ title: p.title, fields: fieldsToEdit() })}>
                Edit first
              </Button>
            )}
            <Button icon={<CloseOutlined aria-hidden />} loading={reject.isPending} onClick={() => reject.mutate()}>Reject</Button>
          </div>
          {editing && !editing.title.trim() && <p className="aqd-problem" role="alert">The title cannot be empty.</p>}
          {edited && !edited.ok && <p className="aqd-problem" role="alert">{edited.error}</p>}
          {failed && <Alert type="error" showIcon title={errorText(failed)} />}
        </div>
      )}
    </div>
  );
}
