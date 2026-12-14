import { InboxOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Form, Input, Modal, Select, Table, Tag, Typography, Upload } from "antd";
import type { UploadFile } from "antd";
import { useEffect, useState } from "react";
import { api, apiUrl, csrfHeader, type Proceeding } from "@caseorg/api-client/api";
import type { MailImportResult } from "./types";

const INBOX = "__inbox__";

function newRequestId() {
  return crypto.randomUUID().replace(/-/g, "");
}

function asUploadFiles(files: File[]): UploadFile[] {
  return files.map((f, i) => ({
    uid: `drop-${Date.now()}-${i}`,
    name: f.name,
    size: f.size,
    type: f.type,
    originFileObj: f as UploadFile["originFileObj"],
  }));
}

/**
 * Import into Correspondence: emails (.eml, .msg, .mbox) and letters or other documents (PDF, Word…). Everything
 * imported here is correspondence, never evidence. Each file keeps its request id, so retrying never duplicates.
 */
export function MailImportModal({
  code,
  open,
  onClose,
  inEvidence = false,
  droppedFiles,
}: {
  code: string;
  open: boolean;
  onClose: () => void;
  /** Also make a separate evidence copy of each message or letter (the original stays in Correspondence). */
  inEvidence?: boolean;
  /** Files dropped on the screen; added to the list. */
  droppedFiles?: File[];
}) {
  const queryClient = useQueryClient();
  const [form] = Form.useForm();
  const [files, setFiles] = useState<UploadFile[]>([]);
  const [ids] = useState(() => new Map<string, string>());
  const [results, setResults] = useState<MailImportResult[]>([]);
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });

  useEffect(() => {
    if (open) form.setFieldValue("proceeding", code || INBOX);
  }, [open, code, form]);

  useEffect(() => {
    if (open && droppedFiles?.length) setFiles((prev) => [...prev, ...asUploadFiles(droppedFiles)]);
  }, [open, droppedFiles]);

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
    body.append("destination", "correspondence");
    if (inEvidence) body.append("in_evidence", "true");
    try {
      const res = await fetch(apiUrl("imports/mail-files"), {
        method: "POST",
        body,
        credentials: "same-origin",
        headers: { "X-CSRFToken": csrfHeader(), Accept: "application/json" },
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(json.detail ?? `Import failed (${res.status})`);
      setResults(json.results as MailImportResult[]);
      queryClient.invalidateQueries({ queryKey: ["correspondence"] });
      queryClient.invalidateQueries({ queryKey: ["case-correspondence"] });
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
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
      title="Import into Correspondence"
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
          fileList={files}
          beforeUpload={() => false}
          onChange={({ fileList }) => setFiles(fileList)}
        >
          <div style={{ margin: 0 }}>
            <InboxOutlined aria-hidden /> Drop emails or letters here, or click to choose
          </div>
          <Typography.Text type="secondary" style={{ fontSize: 12, display: "block" }}>
            Emails (.eml, .msg, .mbox) are read with their attachments. Letters and other documents (PDF, Word…) are
            filed as letters. Everything goes into Correspondence, not Evidence; originals are stored read-only.
          </Typography.Text>
        </Upload.Dragger>
        <Form.Item name="proceeding" label="Use in" style={{ marginTop: 12, marginBottom: 8 }} rules={[{ required: true }]}>
          <Select
            options={[
              ...(proceedings.data ?? []).map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` })),
              { value: INBOX, label: "Correspondence inbox — sort to a case later" },
            ]}
          />
        </Form.Item>
        <Form.Item
          name="custodian"
          label="Custodian"
          tooltip="Whose mailbox. An address here sets the direction."
          style={{ marginBottom: 8 }}
        >
          <Input placeholder="Mailbox owner or address" maxLength={200} />
        </Form.Item>
        <Form.Item name="received_from" label="Received from" style={{ marginBottom: 8 }}>
          <Input placeholder="Source of the mail export" maxLength={200} />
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
