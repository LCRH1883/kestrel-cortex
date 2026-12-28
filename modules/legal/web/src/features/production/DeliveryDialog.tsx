import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App, DatePicker, Input, Modal, Select } from "antd";
import dayjs from "dayjs";
import { useState } from "react";
import { productionApi, productionKeys } from "./api";
import type { DeliveryMethod, EditionDetail, ProductionRow } from "./types";
import { DELIVERY_METHODS, deliveryProblem } from "./words";
import { formatDate } from "@caseorg/ui/time/zoneTime";

/** "Record that I sent this": when, how and to whom a frozen edition was sent. The record never changes; a
 * correction is another record. Exporting a folder never counts as sending it. */
export function RecordSentModal({ code, production, edition, onClose }: {
  code: string; production: ProductionRow; edition: EditionDetail; onClose: () => void;
}) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const today = dayjs().format("YYYY-MM-DD");
  const frozenOn = edition.frozen_at ? dayjs(edition.frozen_at).format("YYYY-MM-DD") : null;
  const [form, setForm] = useState({
    delivered_on: today, method: "" as DeliveryMethod | "", recipient: production.recipient, note: "",
  });
  const problem = deliveryProblem(form, frozenOn, today);
  const save = useMutation({
    mutationFn: () => productionApi.recordDelivery(code, edition.id, { ...form, method: form.method as DeliveryMethod }),
    onSuccess: (d) => {
      void qc.invalidateQueries({ queryKey: productionKeys.list(code) });
      void qc.invalidateQueries({ queryKey: productionKeys.edition(code, edition.id) });
      void qc.invalidateQueries({ queryKey: ["production-status", code] });
      message.success(`Recorded: edition ${edition.number} sent on ${formatDate(d.delivered_on)} to ${d.recipient}.`);
      onClose();
    },
  });
  return (
    <Modal open title={`Record that you sent edition ${edition.number} of “${production.title}”`} okText="Record"
      onCancel={onClose} okButtonProps={{ disabled: !!problem, loading: save.isPending }} onOk={() => save.mutate()}
      destroyOnHidden>
      <p>Only you know whether you sent it: exporting the folder doesn't count. This record can't be changed later; to
        correct it, record it again.</p>
      <label className="field-label" htmlFor="prd-sent-on">Date sent</label>
      <DatePicker id="prd-sent-on" format="YYYY-MM-DD" allowClear={false} style={{ width: "100%" }}
        value={form.delivered_on ? dayjs(form.delivered_on) : null}
        disabledDate={(d) => d.format("YYYY-MM-DD") > today || (!!frozenOn && d.format("YYYY-MM-DD") < frozenOn)}
        onChange={(d) => setForm((f) => ({ ...f, delivered_on: d ? d.format("YYYY-MM-DD") : "" }))} />
      <label className="field-label" htmlFor="prd-sent-method">How</label>
      <Select id="prd-sent-method" style={{ width: "100%" }} placeholder="Choose how you sent it"
        value={form.method || undefined} options={DELIVERY_METHODS}
        onChange={(method: DeliveryMethod) => setForm((f) => ({ ...f, method }))} />
      <label className="field-label" htmlFor="prd-sent-to">To</label>
      <Input id="prd-sent-to" value={form.recipient} maxLength={200} placeholder="e.g. Defendant's counsel"
        onChange={(e) => setForm((f) => ({ ...f, recipient: e.target.value }))} />
      <label className="field-label" htmlFor="prd-sent-note">Note (optional)</label>
      <Input.TextArea id="prd-sent-note" value={form.note} maxLength={2000} autoSize={{ minRows: 2, maxRows: 5 }}
        placeholder="e.g. Sent with a covering letter"
        onChange={(e) => setForm((f) => ({ ...f, note: e.target.value }))} />
      {problem && <p className="muted" role="status" style={{ marginTop: 8 }}>{problem}</p>}
      {save.isError && <Alert type="error" title={save.error.message} style={{ marginTop: 8 }} />}
    </Modal>
  );
}
