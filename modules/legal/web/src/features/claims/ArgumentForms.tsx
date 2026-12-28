import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Form, Input, Radio, Select } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { PartySelect } from "@caseorg/ui/parties/PartySelect";
import { shownWords } from "@caseorg/viewers/pdf/cite";
import { DIRECTIONS, type EvidenceUse } from "@caseorg/viewers/pdf/types";
import { locatorOf } from "./EvidenceUses";
import type { ArgumentRow, ArgumentSide, LegalBrief } from "./legalApi";

export const SIDES: { value: ArgumentSide; label: string }[] = [
  { value: "ours", label: "Our side" },
  { value: "opposing", label: "Opposing" },
  { value: "neutral", label: "Neutral" },
];

/** A new argument for one side of the claim, in the right panel. */
export function NewArgumentForm({
  code,
  brief,
  side,
  onClose,
}: {
  code: string;
  brief: LegalBrief;
  side: ArgumentSide;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();
  const parties = brief.positions.map((p) => p.party);
  const save = useMutation({
    mutationFn: (values: Record<string, unknown>) =>
      api(`proceedings/${code}/claims/${brief.local_id}/arguments`, {
        method: "POST",
        body: JSON.stringify({ ...values, side }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["brief", code, brief.local_id] });
      message.success("Argument added");
      form.resetFields();
      onClose();
    },
    onError: (e: Error) => message.error(e.message),
  });
  const defaultParty = parties.find((p) => p.side === side)?.id;

  return (
    <div className="cl-form" role="form" aria-label="New argument">
      <div className="cl-meta">
        <span className="mono">{brief.local_id}</span> · {brief.title} ·{" "}
        {SIDES.find((s) => s.value === side)?.label}
      </div>
      <Form
        form={form}
        layout="vertical"
        requiredMark={false}
        initialValues={{ party_id: defaultParty, status: "draft" }}
        onFinish={(v) => save.mutate(v)}
      >
        <Form.Item name="title" label="Proposition" rules={[{ required: true, message: "State the proposition" }]}>
          <Input autoFocus />
        </Form.Item>
        <Form.Item name="party_id" label="Advanced by">
          <PartySelect label="Advanced by" placeholder="No party" parties={parties} />
        </Form.Item>
        <Form.Item name="text" label="Reasoning" extra="Say which parts are allegations, which are inferences, and whose.">
          <Input.TextArea autoSize={{ minRows: 4, maxRows: 12 }} />
        </Form.Item>
        <Form.Item name="open_questions" label="Open questions and gaps">
          <Input.TextArea autoSize={{ minRows: 2, maxRows: 6 }} />
        </Form.Item>
        <Form.Item name="status" label="Status">
          <Radio.Group aria-label="Status" options={[{ value: "draft", label: "Draft" }, { value: "final", label: "Final" }]} />
        </Form.Item>
        <div className="cl-form-actions">
          <Button type="primary" htmlType="submit" loading={save.isPending}>
            Add argument
          </Button>
          <Button onClick={onClose}>Cancel</Button>
        </div>
      </Form>
    </div>
  );
}

/** Link one of the claim's passages to an argument. */
export function LinkEvidenceForm({
  code,
  argument,
  onClose,
}: {
  code: string;
  argument: ArgumentRow;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [useId, setUseId] = useState<number | undefined>();
  const [role, setRole] = useState("supports");
  const [note, setNote] = useState("");
  const queryKey = ["argument-evidence-options", code, argument.id];
  const path = `proceedings/${code}/arguments/${argument.id}`;
  const available = useQuery({
    queryKey,
    queryFn: () => api<EvidenceUse[]>(`${path}/evidence-options`),
    staleTime: 0,
  });
  const ready = available.isSuccess && !available.isFetching;
  const uses = available.data ?? [];
  const selected = uses.find((use) => use.id === useId);
  const save = useMutation({
    mutationFn: (id: number) =>
      api(`${path}/evidence`, {
        method: "POST",
        body: JSON.stringify({ use_id: id, role, note }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["brief", code, argument.claim] });
      void qc.invalidateQueries({ queryKey });
      void qc.invalidateQueries({ queryKey: ["record-links", code] });
      onClose();
    },
    onError: (e: Error) => message.error(e.message),
  });
  return (
    <div className="cl-form" role="form" aria-label={`Link evidence to ${argument.title}`}>
      <div className="cl-meta">Argument: {argument.title}</div>
      {available.isFetching && <div role="status">Loading passages…</div>}
      {available.isError && !available.isFetching && (
        <div role="alert">Could not load passages. <Button onClick={() => void available.refetch()}>Retry</Button></div>
      )}
      {ready && uses.length === 0 && (
        <div className="muted">No available passages linked to this allegation or its propositions.</div>
      )}
      {ready && uses.length > 0 ? (
        <Form layout="vertical" requiredMark={false} onFinish={() => selected && save.mutate(selected.id)}>
          <Form.Item label="Passage linked to the allegation or a proposition">
            <Select
              autoFocus
              value={useId}
              onChange={setUseId}
              showSearch={{ optionFilterProp: "label" }}
              options={uses.map((u) => ({
                value: u.id,
                label: `${u.proposition?.local_id ?? u.claim} · ${u.label} v${u.version} · ${locatorOf(u)} (${u.direction_label}): ${shownWords(u, 70)}`,
              }))}
            />
          </Form.Item>
          <Form.Item label="For this argument it">
            <Select value={role} onChange={setRole} options={DIRECTIONS} className="cl-pick-role" />
          </Form.Item>
          <Form.Item label="Note (optional)">
            <Input.TextArea autoSize={{ minRows: 2, maxRows: 6 }} value={note} onChange={(e) => setNote(e.target.value)} />
          </Form.Item>
          <div className="cl-form-actions">
            <Button type="primary" htmlType="submit" disabled={!selected} loading={save.isPending}>
              Link
            </Button>
            <Button onClick={onClose}>Cancel</Button>
          </div>
        </Form>
      ) : (
        <div className="cl-form-actions">
          <Button onClick={onClose}>Close</Button>
        </div>
      )}
    </div>
  );
}
