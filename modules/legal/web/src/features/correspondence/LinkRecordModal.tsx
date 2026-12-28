import { useQuery } from "@tanstack/react-query";
import { Alert, Form, Modal, Select } from "antd";
import { useEffect, useState } from "react";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { listCaseCorrespondence, type CaseCorrespondenceEntry } from "./api";
import type { LetterRequestsData } from "./requestsApi";

export type RecordKind = "dispatch" | "draft" | "acknowledgment" | "response";
const KINDS: { value: RecordKind; label: string }[] = [
  { value: "response", label: "Response" }, { value: "acknowledgment", label: "Acknowledgment" },
  { value: "dispatch", label: "Dispatched copy" }, { value: "draft", label: "Draft version" },
];

/** Link a reply or an acknowledgment to a request, or this letter's own draft or sent copy to it. */
export function LinkRecordModal({ code, entry, data, start, onClose }: {
  code: string;
  entry: CaseCorrespondenceEntry;
  data: LetterRequestsData;
  /** Open with this kind, and with this request when it came from a request's row. */
  start?: { kind: RecordKind; request?: number };
  onClose: () => void;
}) {
  const [form] = Form.useForm();
  const [kind, setKind] = useState<RecordKind>("response");
  const [sourceId, setSourceId] = useState<number>();
  const entries = useQuery({ queryKey: ["case-correspondence", code], queryFn: () => listCaseCorrespondence(code), enabled: !!start });
  useEffect(() => {
    if (!start) return;
    form.resetFields();
    form.setFieldValue("request_id", start.request);
    setKind(start.kind);
    setSourceId(undefined);
    data.record.reset();
  }, [start]); // eslint-disable-line react-hooks/exhaustive-deps

  const own = kind === "dispatch" || kind === "draft";
  const optional = own || kind === "acknowledgment";
  const versions = (own ? entry : entries.data?.items.find((row) => row.id === sourceId))?.versions.filter((v) =>
    !(v.evidence && "restricted" in v.evidence)
    && (kind !== "draft" || v.stage === "draft" && (v.has_body_snapshot || !!v.evidence))
    && (kind !== "dispatch" || v.stage === "sent_copy" && !!v.evidence)) ?? [];
  const error = entries.error || data.record.error;
  return (
    <Modal title={own ? "Link a copy of this letter" : "Link a reply"} open={!!start} onCancel={onClose} okText="Link record"
      confirmLoading={data.record.isPending} onOk={() => form.submit()} forceRender>
      {error && <Alert type="error" showIcon title={error.message} />}
      <Form form={form} layout="vertical" requiredMark={false}
        onFinish={(values) => data.record.mutate({ ...values, kind }, { onSuccess: onClose })}>
        <Form.Item label="Record type">
          <Select value={kind} options={KINDS} aria-label="Record type" onChange={(next) => {
            form.resetFields(["entry_id", "version_id"]);
            setSourceId(undefined);
            setKind(next);
          }} />
        </Form.Item>
        <Form.Item name="request_id" label="Request" rules={[{ required: !optional, message: "Choose the request it answers" }]}>
          <Select allowClear={optional} placeholder={optional ? "Entire letter" : "Select a request"}
            options={data.requests.map((r) => ({ value: r.id, label: r.subject }))} />
        </Form.Item>
        {!own && (
          <Form.Item name="entry_id" label="Related correspondence" rules={[{ required: true, message: "Choose the letter or email" }]}
            extra="Letters written here and email you track.">
            <Select showSearch optionFilterProp="label" onChange={(id) => {
              setSourceId(id);
              form.setFieldValue("version_id", undefined);
            }} options={entries.data?.items.filter((row) => row.id !== entry.id).map((row) => ({
              value: row.id, label: [row.subject, formatDate(row.correspondence_date)].filter(Boolean).join(" · "),
            }))} />
          </Form.Item>
        )}
        <Form.Item name="version_id" label={own ? "Version" : "Version (optional)"} rules={[{ required: own, message: "Choose the version" }]}>
          <Select allowClear={!own} disabled={!own && !sourceId} notFoundContent={own ? "No version of that kind yet" : undefined}
            options={versions.map((v) => ({ value: v.id, label: `v${v.version_number} · ${v.stage_label}` }))} />
        </Form.Item>
      </Form>
    </Modal>
  );
}
