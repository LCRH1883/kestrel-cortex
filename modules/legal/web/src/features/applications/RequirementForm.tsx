import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Modal, Select } from "antd";
import { useId, useState } from "react";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { documentsUrl, readerUrl } from "@caseorg/ui/links/urls";
import { PartySelect } from "@caseorg/ui/parties/PartySelect";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { DueDateFields } from "../calendar/DueDateFields";
import { addDirectOrderTerm, addOrderTerm, decideOrderSuggestion, listOrderDocuments, updateOrderTerm } from "./api";
import { editedSuggestion, suggestionDraft, type OrderSuggestion } from "./orderSuggestion";
import { bodyOf, DIRECT, directOf, draftOf, problemOf } from "./requirementDraft";
import type { OrderRequirements, Requirement } from "./requirementTypes";
import { CHANGE_OPTIONS, orderAndPlace, titleOf } from "./requirementWords";
import { NEW_PLACE } from "@caseorg/core-web/features/settings/newWindow";

/** Where the words can come from before the written order arrives. */
const UNWRITTEN = [
  { value: "provisional_note", label: "My own note" },
  { value: "clerk_note", label: "A clerk's note" },
  { value: "transcript", label: "A transcript" },
];

/** Add what an order requires, or change one already entered. A person copies the words and gives the place and date. */
export function RequirementForm({ code, data, parties, requirement, suggestion, applicationId, onClose, onSaved }: {
  code: string;
  data: OrderRequirements;
  parties: ProceedingParty[];
  /** The one to change; null adds a new one. */
  requirement: Requirement | null;
  /** What AI found, to change before accepting it. Its words, page and order stay as found. */
  suggestion?: OrderSuggestion;
  /** The application open beside the list, whose result a new one most likely belongs to. */
  applicationId: number | null;
  onClose: () => void;
  onSaved: (termId: number, application: Requirement["application"]) => Promise<void> | void;
}) {
  const id = useId();
  const editing = requirement !== null;
  const { results } = data;
  const [draft, setDraft] = useState(() => (suggestion ? suggestionDraft(suggestion) : draftOf(requirement, results, applicationId)));
  const [tried, setTried] = useState(false);
  const set = (patch: Partial<typeof draft>) => { setDraft((d) => ({ ...d, ...patch })); save.reset(); };
  const docs = useQuery({ queryKey: ["order-documents", code], queryFn: () => listOrderDocuments(code) });
  const order = docs.data?.find((d) => d.version_id === draft.version);
  const found = !!suggestion;
  const direct = !editing && !found && draft.result === DIRECT;
  const problem = problemOf(draft, results, editing);

  const save = useMutation({
    mutationFn: async () => {
      if (suggestion) {
        const { proposal } = await decideOrderSuggestion(code, suggestion.id, "accept", editedSuggestion(suggestion, draft));
        return onSaved(Number(proposal.created_object_id), results.find((r) => r.id === draft.result)?.application ?? null);
      }
      const body = bodyOf(draft, editing);
      const application = (requirement ?? results.find((r) => r.id === draft.result))?.application ?? null;
      const appId = application?.id ?? null;
      const term = requirement ? await updateOrderTerm(code, appId, requirement.id, body)
        : direct ? await addDirectOrderTerm(code, { ...body, ...directOf(draft) })
          : await addOrderTerm(code, appId, draft.result!, body);
      await onSaved(term.id, application);
    },
    onSuccess: onClose,
  });

  /** Choosing the order also chooses the result it was recorded for, when there is exactly one. */
  function chooseOrder(version: number | null) {
    const family = docs.data?.find((d) => d.version_id === version)?.family_id;
    const matching = family ? results.filter((r) => r.order_family_id === family) : [];
    set({ version, ...(!editing && matching.length === 1 ? { result: matching[0].id } : {}) });
  }
  const page = Number(draft.page) || null;
  const earlier = data.requirements.filter((r) => r.state !== "changed" && r.id !== requirement?.id);

  return (
    <Modal open width={720} title={editing ? "Change what an order requires" : found ? "Change before you accept" : "Add what an order requires"} onCancel={onClose}
      mask={{ closable: false }}
      footer={
        <div className="req-foot">
          {!editing && !found && <Checkbox checked={draft.task} onChange={(e) => set({ task: e.target.checked })}>Also make a task to check on it</Checkbox>}
          <Button type="text" onClick={onClose}>Cancel</Button>
          <Button type="primary" loading={save.isPending} onClick={() => { setTried(true); if (!problem) save.mutate(); }}>
            {editing ? "Save" : found ? "Accept" : "Add"}
          </Button>
        </div>
      }>
      <div className="req-form">
        {!editing && results.length > 0 && (
          <div className="due-field">
            <label htmlFor={`${id}-result`}>Result it belongs to</label>
            <Select id={`${id}-result`} value={draft.result ?? undefined} placeholder="Choose a recorded result…"
              onChange={(result: number) => set({ result })}
              options={[...results.map((r) => ({
                value: r.id, label: [r.application?.title ?? r.name, formatDate(r.pronounced_on), r.source_quality_label].filter(Boolean).join(" · "),
              })), { value: DIRECT, label: "Another order, made without an application" }]} />
          </div>
        )}
        <div className="req-place">
          <div className="due-field">
            <label htmlFor={`${id}-order`}>Order</label>
            <Select id={`${id}-order`} disabled={found} allowClear showSearch optionFilterProp="label" loading={docs.isPending}
              placeholder="Choose the court's document…" value={draft.version ?? undefined} onChange={(v?: number) => chooseOrder(v ?? null)}
              options={(docs.data ?? []).map((d) => ({ value: d.version_id, label: d.label }))} />
          </div>
          <div className="due-field">
            <label htmlFor={`${id}-page`}>Page</label>
            <Input id={`${id}-page`} disabled={found} inputMode="numeric" value={draft.page} onChange={(e) => set({ page: e.target.value })} />
          </div>
          <div className="due-field">
            <label htmlFor={`${id}-para`}>Paragraph</label>
            <Input id={`${id}-para`} maxLength={30} value={draft.paragraph} onChange={(e) => set({ paragraph: e.target.value })} />
          </div>
        </div>
        {docs.isError && <Alert type="error" showIcon title="The case's orders could not be listed." />}
        {docs.data?.length === 0 && (
          <p className="req-hint">No made order in this case yet. Add it in <RefLink to={documentsUrl(code)}>court documents</RefLink>, or leave
            this empty if the written order has not arrived.</p>
        )}
        {direct && (
          <div className="req-direct">
            <div className="due-field req-day">
              <label htmlFor={`${id}-made`}>Made on (optional)</label>
              <Input id={`${id}-made`} type="date" max={data.today} value={draft.made} onChange={(e) => set({ made: e.target.value })} />
            </div>
            {draft.version === null && <>
              <div className="due-field">
                <label htmlFor={`${id}-name`}>Name of the order</label>
                <Input id={`${id}-name`} maxLength={200} placeholder="e.g. Case plan order" value={draft.name}
                  onChange={(e) => set({ name: e.target.value })} />
              </div>
              <div className="due-field">
                <label htmlFor={`${id}-source`}>The words come from</label>
                <Select id={`${id}-source`} value={draft.source} onChange={(source) => set({ source })} options={UNWRITTEN} />
              </div>
            </>}
          </div>
        )}
        <div className="due-field">
          <label htmlFor={`${id}-text`}>What the order says</label>
          <Input.TextArea id={`${id}-text`} readOnly={found} autoSize={{ minRows: 2, maxRows: 10 }} value={draft.text} onChange={(e) => set({ text: e.target.value })} />
          <span className="req-hint">{suggestion?.payload.read_from ? "Read from a scan. These words cannot be changed here. If they are wrong, dismiss the suggestion and add it yourself."
            : found ? "As written in the order. These words cannot be changed here." : "Copy the exact words."}{" "}
            {order?.reader && (
              <a className="req-link" href={readerUrl(code, order.reader.label, order.reader.version, page)} target="_blank" rel="noopener">
                Open the order{page ? " at this page" : ""}<span className="sr-only"> in a new {NEW_PLACE}</span>
              </a>
            )}
          </span>
        </div>
        <div className="due-field">
          <label htmlFor={`${id}-short`}>In short (optional)</label>
          <Input id={`${id}-short`} maxLength={240} value={draft.summary} onChange={(e) => set({ summary: e.target.value })} />
        </div>
        <div className="due-field">
          <label htmlFor={`${id}-who`}>Who must do it</label>
          <div className="req-who"><PartySelect id={`${id}-who`} parties={parties} value={draft.who} onChange={(who) => set({ who })} /></div>
          <span className="req-hint">If it binds two people, add it once for each. One may do it and the other not.</span>
        </div>
        <DueDateFields value={draft.due} onChange={(due) => set({ due })} />
        {!editing && !found && earlier.length > 0 && (
          <div className="req-changes">
            <div className="due-field">
              <label htmlFor={`${id}-changes`}>Does this change an earlier requirement?</label>
              <Select id={`${id}-changes`} showSearch optionFilterProp="label" value={draft.changes ?? 0}
                onChange={(v: number) => set({ changes: v || null })}
                options={[{ value: 0, label: "No" }, ...earlier.map((r) => ({ value: r.id, label: `${titleOf(r)} (${orderAndPlace(r)})` }))]} />
            </div>
            {draft.changes && (
              <div className="due-field">
                <label htmlFor={`${id}-how-changed`}>What it did</label>
                <Select id={`${id}-how-changed`} value={draft.how} onChange={(how) => set({ how })} options={CHANGE_OPTIONS} />
              </div>
            )}
          </div>
        )}
        <div className="due-field">
          <label htmlFor={`${id}-notes`}>Notes (optional)</label>
          <Input.TextArea id={`${id}-notes`} autoSize={{ minRows: 1, maxRows: 6 }} value={draft.notes} onChange={(e) => set({ notes: e.target.value })} />
        </div>
        {(save.error || (tried && problem)) && <Alert type="error" showIcon role="alert" title={(tried && problem) || save.error?.message} />}
      </div>
    </Modal>
  );
}
