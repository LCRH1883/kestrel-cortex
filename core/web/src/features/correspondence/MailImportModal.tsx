import { InboxOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Form, Input, Modal, Select, Table, Tag, Typography, Upload } from "antd";
import type { UploadFile } from "antd";
import { useState } from "react";
import { api, csrfHeader, type Proceeding } from "@caseorg/api-client/api";
import type { MailImportResult } from "./types";

const INBOX = "__inbox__";

function newRequestId() {
  return crypto.randomUUID().replace(/-/g, "");
}

/** Upload .eml / .mbox / .msg files. Each file keeps its request id, so retrying never duplicates. */
export function MailImportModal({ code, open, onClose }: { code: string; open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [form] = Form.useForm();
  const [files, setFiles] = useState<UploadFile[]>([]);
  const [ids] = useState(() => new Map<string, string>());
  const [results, setResults] = useState<MailImportResult[]>([]);
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });

  async function submit() {
    const values = await form.validateFields();
    setBusy(true);
    setError(undefined);
    const body = new FormData();
    for (const f of files) {
      if (!ids.has(f.uid)) ids.set(f.uid, newRequestId());
      body.append("files", f.originFileObj as File, f.name);
      body.append("request_ids", ids.get(f.uid)!);
    }
    body.append("proceeding", values.proceeding === INBOX ? "" : values.proceeding);
    body.append("custodian", values.custodian ?? "");
    body.append("received_from", values.received_from ?? "");
    try {
      const res = await fetch("/api/imports/mail-files", {
        method: "POST",
        body,
        credentials: "same-origin",
        headers: { "X-CSRFToken": csrfHeader(), Accept: "application/json" },
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(json.detail ?? `Import failed (${res.status})`);
      setResults(json.results as MailImportResult[]);
      queryClient.invalidateQueries({ queryKey: ["correspondence"] });
      queryClient.invalidateQueries({ queryKey: ["evidence"] });
    } catch (e) {
      setError(`${(e as Error).message}. Retrying is safe: the same files keep their request ids.`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={open}
      title="Import email files"
      okText={results.length ? "Import again" : "Import"}
      onOk={submit}
      okButtonProps={{ disabled: files.length === 0, loading: busy }}
      onCancel={onClose}
      cancelText="Close"
      width={640}
      destroyOnHidden
    >
      <Form
        form={form}
        layout="horizontal"
        labelCol={{ flex: "128px" }}
        labelAlign="start"
        colon={false}
        initialValues={{ proceeding: code }}
      >
        <Upload.Dragger
          className="corr-dragger"
          multiple
          accept=".eml,.mbox,.msg,message/rfc822"
          fileList={files}
          beforeUpload={() => false}
          onChange={({ fileList }) => setFiles(fileList)}
        >
          <div style={{ margin: 0 }}>
            <InboxOutlined aria-hidden /> Drop .eml, .msg or .mbox files here, or click to choose
          </div>
          <Typography.Text type="secondary" style={{ fontSize: 12, display: "block" }}>
            Originals are stored unchanged before anything is parsed. Attachments become their own evidence items.
            Outlook .msg files are parsed with extract-msg; the .msg itself stays the original.
          </Typography.Text>
        </Upload.Dragger>
        <Form.Item name="proceeding" label="Use in" style={{ marginTop: 12, marginBottom: 8 }} rules={[{ required: true }]}>
          <Select
            options={[
              ...(proceedings.data ?? []).map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` })),
              { value: INBOX, label: "Inbox — decide later (visible in no proceeding)" },
            ]}
          />
        </Form.Item>
        <Form.Item
          name="custodian"
          label="Custodian"
          tooltip="Whose mailbox. An address here sets the direction."
          style={{ marginBottom: 8 }}
        >
          <Input placeholder="e.g. jordan.lee@example.invalid" maxLength={200} />
        </Form.Item>
        <Form.Item name="received_from" label="Received from" style={{ marginBottom: 8 }}>
          <Input placeholder="e.g. own mailbox export" maxLength={200} />
        </Form.Item>
      </Form>
      {error && <Alert type="error" showIcon title={error} />}
      {results.length > 0 && (
        <Table<MailImportResult>
          size="small"
          rowKey="request_id"
          pagination={false}
          dataSource={results}
          columns={[
            { title: "File", dataIndex: "filename" },
            { title: "Label", dataIndex: "label", render: (v) => <span className="num">{v}</span> },
            {
              title: "Result",
              render: (_, r) => (
                <div>
                  <Tag color={r.status === "error" ? "error" : r.status === "replayed" ? "default" : "success"}>
                    {r.status}
                  </Tag>
                  {r.parse_status && <Tag>{r.parse_status}</Tag>}
                  <div style={{ fontSize: 12 }}>
                    {r.parse_message}
                    {r.children?.length ? ` ${r.children.length} attachment item(s).` : ""}
                    {r.messages?.length ? ` ${r.messages.length} message(s).` : ""}
                  </div>
                  {r.errors?.map((e) => (
                    <Typography.Text key={e} type="danger" style={{ display: "block", fontSize: 12 }}>
                      {e}
                    </Typography.Text>
                  ))}
                </div>
              ),
            },
          ]}
        />
      )}
    </Modal>
  );
}
