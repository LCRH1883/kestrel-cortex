import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Form, Input, Modal, Select } from "antd";
import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { readerUrl } from "@caseorg/ui/links/urls";
import { passageText } from "@caseorg/viewers/pdf/cite";
import type { GraphNode } from "../api";
import { incidentApi } from "../incidents/api";

export type RecordDialog = { mode: "relation" | "compare"; node: Pick<GraphNode, "id" | "label">; code: string };

const relationKinds = [
  { value: "precedes", label: "Precedes" },
  { value: "contributed_to", label: "Is said to have contributed to" },
  { value: "alternative_explanation", label: "Is put forward as an alternative explanation of" },
] as const;

type RelationKind = (typeof relationKinds)[number]["value"];

export function MapRecordDialog({ dialog, nodes, onClose }: { dialog: RecordDialog; nodes: GraphNode[]; onClose: () => void }) {
  const { node, code, mode } = dialog;
  const eventId = Number(node.id.split(":")[1]);
  const qc = useQueryClient();
  const formId = useId();
  const [selection, setSelection] = useState<number[]>([]);
  const event = useQuery({
    queryKey: ["map-event-accounts", code, eventId],
    queryFn: () => incidentApi.event(code, eventId),
    enabled: mode === "compare",
  });
  const save = useMutation({
    mutationFn: (input: { kind: RelationKind; target: number; anchor?: number; explanation?: string }) =>
      incidentApi.createRelation(code, {
        from_event: eventId,
        to_event: input.target,
        kind: input.kind,
        explanation: input.explanation?.trim(),
        sources: input.anchor ? [{ anchor_id: input.anchor, direction: "supports" }] : [],
      }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["graph", code] });
      onClose();
    },
  });
  const cases = nodes.filter((n) => n.cases.includes(code));
  const options = (kind: GraphNode["kind"]) => cases.filter((n) => n.kind === kind && n.id !== node.id)
    .map((n) => ({ value: Number(n.id.split(":")[1]), label: n.label }));
  const accounts = event.data?.accounts ?? [];

  if (mode === "compare") {
    return (
      <Modal open width={800} title={`Compare accounts · ${node.label}`} onCancel={onClose} footer={null}>
        {event.isError && <Alert type="error" title={event.error.message} />}
        {event.isSuccess && accounts.length < 2 && <p>Fewer than two accounts are visible for this event.</p>}
        {accounts.length >= 2 && <>
          <Select mode="multiple" maxCount={2} showSearch optionFilterProp="label" className="mp-compare-pick"
            aria-label="Choose two accounts" placeholder="Choose two accounts" value={selection} onChange={setSelection}
            options={accounts.map((a) => ({ value: a.id, label: `${a.party?.name ?? a.source?.label ?? a.relation_label} · ${a.recorded_on ? formatDate(a.recorded_on) : "Statement date unknown"} · #${a.id}` }))} />
          <div className="mp-compare">
            {selection.map((id) => accounts.find((a) => a.id === id)).map((a) => a && (
              <section key={a.id}>
                <h3>{a.party?.name ?? a.relation_label}</h3>
                <p>Event date given · {dateText(a.date_label)}</p>
                <p>Statement date · {a.recorded_on ? formatDate(a.recorded_on) : "Unknown"}</p>
                {a.wording && <p>{a.wording}</p>}
                {a.source?.quote && <blockquote>{passageText(a.source)}</blockquote>}
                {a.source && <Link to={readerUrl(code, a.source.label, a.source.version, a.source.page_start, { anchor: a.source.anchor_id })}>
                  {a.source.label} v{a.source.version}{a.source.where ? ` · ${a.source.where}` : ""}
                </Link>}
              </section>
            ))}
          </div>
        </>}
      </Modal>
    );
  }

  return (
    <Modal open title="Add proposed relation" onCancel={onClose} okText="Record proposal" confirmLoading={save.isPending}
      okButtonProps={{ form: formId, htmlType: "submit" }}>
      <p>From {node.label}</p>
      <Form id={formId} layout="vertical" initialValues={{ kind: "precedes" }} onFinish={(input) => save.mutate(input)}>
        <Form.Item label="Connection" name="kind" rules={[{ required: true }]}>
          <Select options={[...relationKinds]} />
        </Form.Item>
        <Form.Item label="To event" name="target" rules={[{ required: true }]}>
          <Select showSearch optionFilterProp="label" options={options("event")} />
        </Form.Item>
        <Form.Item noStyle shouldUpdate={(a, b) => a.kind !== b.kind}>
          {({ getFieldValue }) => (
            <Form.Item label="Supporting passage" name="anchor" rules={[{ required: getFieldValue("kind") !== "precedes" }]}>
              <Select allowClear showSearch optionFilterProp="label" options={options("anchor")} />
            </Form.Item>
          )}
        </Form.Item>
        <Form.Item label="Explanation" name="explanation"><Input.TextArea /></Form.Item>
        {save.isError && <Alert type="error" title={save.error.message} />}
      </Form>
    </Modal>
  );
}
