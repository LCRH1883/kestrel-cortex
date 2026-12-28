import { DeleteOutlined } from "@caseorg/ui/icons";
import { Button, Input, Select } from "antd";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { PartySelect } from "@caseorg/ui/parties/PartySelect";
import { DueDateFields } from "../calendar/DueDateFields";
import type { DueDraft } from "../calendar/dueDraft";
import type { PinpointDraft } from "./pinpoint";
import { PinpointFields } from "./PinpointFields";
import { ORDER_TERM_KIND_OPTIONS, type OrderTermKind } from "./types";

export interface TermDraft {
  key: number;
  term_number: string;
  kind: OrderTermKind;
  exact_text: string;
  summary: string;
  request_id: number | null;
  party_bound_id: number | null;
  due: DueDraft;
  notes: string;
  pinpoint: PinpointDraft;
}

/** One term or finding in the Record result window, with the same questions about its date as Add what an order requires. */
export function ResultTermFields({ code, term: t, parties, requestOptions, onChange, onRemove }: {
  code: string;
  term: TermDraft;
  parties: ProceedingParty[];
  requestOptions: { value: number; label: string }[];
  onChange: (patch: Partial<TermDraft>) => void;
  onRemove: () => void;
}) {
  return (
    <div className="apps-term-row">
      <div className="apps-form-grid">
        <div className="apps-field">
          <label className="apps-field-label">Term #</label>
          <Input aria-label="Term number" size="small" placeholder="1" value={t.term_number} onChange={(e) => onChange({ term_number: e.target.value })} />
        </div>
        <div className="apps-field">
          <label className="apps-field-label">Kind</label>
          <Select aria-label="Kind" size="small" value={t.kind} onChange={(kind) => onChange({ kind })} options={ORDER_TERM_KIND_OPTIONS} />
        </div>
        <div className="apps-field">
          <label className="apps-field-label">Bound party</label>
          <PartySelect size="small" label="Bound party" placeholder="Optional…" parties={parties} value={t.party_bound_id}
            onChange={(party_bound_id) => onChange({ party_bound_id })} />
        </div>
      </div>
      <div className="apps-field">
        <label className="apps-field-label">Exact order text</label>
        <Input.TextArea aria-label="Exact order text" size="small" rows={2} placeholder="Exact wording of the order term or finding…"
          value={t.exact_text} onChange={(e) => onChange({ exact_text: e.target.value })} />
      </div>
      <div className="apps-field">
        <label className="apps-field-label">In short (optional)</label>
        <Input aria-label="In short" size="small" maxLength={240} value={t.summary} onChange={(e) => onChange({ summary: e.target.value })} />
      </div>
      <PinpointFields code={code} value={t.pinpoint} onChange={(pinpoint) => onChange({ pinpoint })} />
      <DueDateFields value={t.due} onChange={(due) => onChange({ due })} />
      {requestOptions.length > 0 && (
        <div className="apps-field">
          <label className="apps-field-label">Linked request</label>
          <Select aria-label="Linked request" size="small" allowClear placeholder="Optional…" value={t.request_id ?? undefined}
            onChange={(v) => onChange({ request_id: v ?? null })} options={requestOptions} />
        </div>
      )}
      <div className="apps-form-actions">
        <Button size="small" danger type="text" icon={<DeleteOutlined />} onClick={onRemove}>Remove term</Button>
      </div>
    </div>
  );
}
