import { EditOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { documentsUrl } from "@caseorg/ui/links/urls";
import { updateOrderTerm } from "./api";
import { pinpointBody, pinpointDraft, type PinpointDraft } from "./pinpoint";
import { PinpointFields } from "./PinpointFields";
import type { OrderTermItem } from "./types";

/** Where a recorded term is written in the court's document, or what it still needs, with a small form to change it. */
export function TermPinpoint({ code, appId, term, onSaved }: { code: string; appId: number; term: OrderTermItem; onSaved: () => Promise<void> }) {
  const qc = useQueryClient();
  const [draft, setDraft] = useState<PinpointDraft | null>(null);
  const save = useMutation({
    mutationFn: (d: PinpointDraft) => updateOrderTerm(code, appId, term.id, pinpointBody(d)),
    onSuccess: async () => {
      await onSaved();
      qc.invalidateQueries({ queryKey: ["proof", code] });
      qc.invalidateQueries({ queryKey: ["court-records", code] });
      setDraft(null);
    },
  });
  if (draft)
    return (
      <form
        aria-label="Where the court said it"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate(draft);
        }}
      >
        <PinpointFields code={code} value={draft} onChange={setDraft} />
        {save.error && <Alert type="error" showIcon role="alert" title={save.error.message} />}
        <div className="apps-form-actions">
          <Button size="small" onClick={() => setDraft(null)}>Cancel</Button>
          <Button size="small" type="primary" htmlType="submit" loading={save.isPending}>Save</Button>
        </div>
      </form>
    );
  return (
    <div className="apps-block-text">
      {term.source_document && (
        <div>
          <strong>Where:</strong>{" "}
          {term.source_family_id ? <RefLink to={documentsUrl(code, term.source_family_id)}>{term.source_document}</RefLink> : term.source_document}
          {term.pinpoint && `, ${term.pinpoint}`}
        </div>
      )}
      {term.scope && <div><strong>Scope:</strong> {term.scope}</div>}
      {term.pinpoint_missing && <div>Not available for the proof map: {term.pinpoint_missing}</div>}
      <Button size="small" type="text" icon={<EditOutlined />} onClick={() => { save.reset(); setDraft(pinpointDraft(term)); }}>
        {term.source_document ? "Change where the court said it" : "Add where the court said it"}
      </Button>
    </div>
  );
}
