import { CloudDownloadOutlined, DeleteOutlined, MailOutlined, PlusOutlined, SearchOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  Button,
  Checkbox,
  Divider,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import type { Key } from "react";
import { useState } from "react";
import { api, csrfHeader, type Proceeding } from "@caseorg/api-client/api";

const INBOX = "__inbox__";

interface SyncStateRow {
  folder: string;
  uidvalidity: number | null;
  last_uid: number;
  last_synced_at: string | null;
  last_error: string;
}

interface MailAccountRow {
  id: number;
  name: string;
  kind: "imap" | "microsoft_graph";
  kind_label: string;
  host: string;
  port: number;
  use_tls: boolean;
  username: string;
  secret_env_var: string;
  secret_configured: boolean;
  tenant_id: string;
  client_id: string;
  default_folder: string;
  custodian: string;
  enabled: boolean;
  sync_states: SyncStateRow[];
}

interface PreviewMessage {
  remote_id: string;
  uid: number | null;
  folder: string;
  subject: string;
  sender: string;
  recipients: string[];
  sent_at: string | null;
  size: number | null;
  has_attachments: boolean;
  message_id_header: string;
}

interface PreviewResponse {
  account_id: number;
  folder: string;
  uidvalidity: number | null;
  uidvalidity_changed: boolean;
  messages: PreviewMessage[];
}

interface ImportEntry {
  remote_id: string;
  request_id: string;
  label: string;
  parse_status: string;
  parse_message: string;
  children: string[];
  errors: string[];
}

interface ImportResponse {
  proceeding: string | null;
  account_id: number;
  folder: string;
  uidvalidity: number | null;
  uidvalidity_changed: boolean;
  imported: ImportEntry[];
  skipped: ImportEntry[];
  errors: { remote_id: string; detail: string }[];
}

/** Read-only IMAP & Microsoft Graph account manager with preview-before-import. */
export function MailAccountsModal({ code, open, onClose }: { code: string; open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [addOpen, setAddOpen] = useState(false);
  const [form] = Form.useForm();
  const kind = Form.useWatch("kind", form) ?? "imap";

  const [selectedAccountId, setSelectedAccountId] = useState<number | null>(null);
  const [folder, setFolder] = useState("");
  const [query, setQuery] = useState("");
  const [since, setSince] = useState("");
  const [limit, setLimit] = useState(50);
  const [targetProceeding, setTargetProceeding] = useState(code || INBOX);

  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [importResult, setImportResult] = useState<ImportResponse | null>(null);
  const [busy, setBusy] = useState<"create" | "preview" | "import" | null>(null);
  const [error, setError] = useState<string>();

  const accounts = useQuery({
    queryKey: ["correspondence", "mail-accounts"],
    queryFn: () => api<{ results: MailAccountRow[] }>("correspondence/accounts"),
    enabled: open,
  });
  const proceedings = useQuery({
    queryKey: ["proceedings"],
    queryFn: () => api<Proceeding[]>("proceedings"),
    enabled: open,
  });

  const accountList = accounts.data?.results ?? [];
  const activeAccount = accountList.find((a) => a.id === selectedAccountId) ?? null;

  async function handleCreate() {
    const values = await form.validateFields();
    setBusy("create");
    setError(undefined);
    try {
      const created = await api<MailAccountRow>("correspondence/accounts", {
        method: "POST",
        body: JSON.stringify(values),
      });
      form.resetFields();
      setAddOpen(false);
      setSelectedAccountId(created.id);
      setFolder(created.default_folder);
      queryClient.invalidateQueries({ queryKey: ["correspondence", "mail-accounts"] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function handleDelete(id: number) {
    setError(undefined);
    try {
      const res = await fetch(`/api/correspondence/accounts/${id}`, {
        method: "DELETE",
        credentials: "same-origin",
        headers: { "X-CSRFToken": csrfHeader(), Accept: "application/json" },
      });
      if (!res.ok) {
        const json = await res.json().catch(() => ({}));
        throw new Error(json.detail ?? `Delete failed (${res.status})`);
      }
      if (selectedAccountId === id) {
        setSelectedAccountId(null);
        setPreview(null);
        setSelectedIds([]);
      }
      queryClient.invalidateQueries({ queryKey: ["correspondence", "mail-accounts"] });
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function handlePreview(acc: MailAccountRow) {
    setBusy("preview");
    setError(undefined);
    setImportResult(null);
    setSelectedIds([]);
    try {
      const res = await api<PreviewResponse>(`correspondence/accounts/${acc.id}/preview`, {
        method: "POST",
        body: JSON.stringify({
          folder: folder.trim() || acc.default_folder,
          query: query.trim(),
          since: since.trim(),
          limit,
        }),
      });
      setPreview(res);
      setFolder(res.folder);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function handleImport() {
    if (!activeAccount || selectedIds.length === 0) return;
    setBusy("import");
    setError(undefined);
    try {
      const endpoint =
        targetProceeding && targetProceeding !== INBOX
          ? `proceedings/${targetProceeding}/correspondence/accounts/${activeAccount.id}/import`
          : `correspondence/accounts/${activeAccount.id}/import`;
      const res = await api<ImportResponse>(endpoint, {
        method: "POST",
        body: JSON.stringify({
          folder: preview?.folder || folder.trim() || activeAccount.default_folder,
          remote_ids: selectedIds,
        }),
      });
      setImportResult(res);
      queryClient.invalidateQueries({ queryKey: ["correspondence"] });
      queryClient.invalidateQueries({ queryKey: ["evidence"] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <Modal
      open={open}
      title="Read-only mail accounts"
      onCancel={onClose}
      footer={
        <Button onClick={onClose}>Close</Button>
      }
      width={860}
      destroyOnHidden
    >
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        title="Strictly read-only collection (IMAP BODY.PEEK[] & Microsoft Graph Mail.Read)"
        description="Secrets are never stored in the database — enter only the server environment variable name holding the app password or OAuth bearer token. Gmail accounts are supported read-only over IMAP with an app password (no Gmail API)."
      />

      {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 12 }} />}

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
        <Typography.Text strong>Configured accounts</Typography.Text>
        <Button size="small" icon={<PlusOutlined />} onClick={() => setAddOpen((v) => !v)}>
          {addOpen ? "Cancel new account" : "Add account"}
        </Button>
      </div>

      {addOpen && (
        <Form
          form={form}
          layout="vertical"
          size="small"
          initialValues={{ kind: "imap", port: 993, use_tls: true, default_folder: "INBOX" }}
          style={{ background: "rgba(0,0,0,0.02)", padding: 12, borderRadius: 6, marginBottom: 12 }}
        >
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            <Form.Item name="name" label="Display name" rules={[{ required: true }]} style={{ marginBottom: 6 }}>
              <Input placeholder="e.g. Work Gmail (IMAP) or Office 365" />
            </Form.Item>
            <Form.Item name="kind" label="Connector type" rules={[{ required: true }]} style={{ marginBottom: 6 }}>
              <Select
                onChange={(v) => {
                  form.setFieldValue("default_folder", v === "microsoft_graph" ? "Inbox" : "INBOX");
                  if (v === "microsoft_graph") form.setFieldValue("host", "graph.microsoft.com");
                }}
                options={[
                  { value: "imap", label: "IMAP (covers Gmail with app password)" },
                  { value: "microsoft_graph", label: "Microsoft Graph (Mail.Read)" },
                ]}
              />
            </Form.Item>
            {kind === "imap" && (
              <>
                <Form.Item
                  name="host"
                  label="IMAP host"
                  rules={[{ required: true }]}
                  style={{ marginBottom: 6 }}
                >
                  <Input placeholder="imap.gmail.com" />
                </Form.Item>
                <Space align="baseline">
                  <Form.Item name="port" label="Port" style={{ marginBottom: 6 }}>
                    <InputNumber min={1} max={65535} style={{ width: 90 }} />
                  </Form.Item>
                  <Form.Item name="use_tls" valuePropName="checked" label=" " style={{ marginBottom: 6 }}>
                    <Checkbox>TLS / SSL</Checkbox>
                  </Form.Item>
                </Space>
              </>
            )}
            <Form.Item name="username" label="Account email / username" style={{ marginBottom: 6 }}>
              <Input placeholder="user@example.com" />
            </Form.Item>
            <Form.Item
              name="secret_env_var"
              label="Secret env var name"
              tooltip="Server environment variable holding the IMAP app password or Graph OAuth bearer token."
              rules={[
                { required: true, message: "Enter an environment variable name" },
                { pattern: /^[A-Za-z_][A-Za-z0-9_]*$/, message: "Use letters, digits, and underscores only" },
              ]}
              style={{ marginBottom: 6 }}
            >
              <Input placeholder={kind === "microsoft_graph" ? "MS_GRAPH_TOKEN" : "MAIL_IMAP_PASSWORD"} />
            </Form.Item>
            {kind === "microsoft_graph" && (
              <>
                <Form.Item name="tenant_id" label="Entra tenant ID (optional)" style={{ marginBottom: 6 }}>
                  <Input placeholder="common or tenant UUID" />
                </Form.Item>
                <Form.Item name="client_id" label="Entra client ID (optional)" style={{ marginBottom: 6 }}>
                  <Input placeholder="Application (client) ID" />
                </Form.Item>
              </>
            )}
            <Form.Item name="default_folder" label="Default folder" style={{ marginBottom: 6 }}>
              <Input placeholder={kind === "microsoft_graph" ? "Inbox" : "INBOX"} />
            </Form.Item>
            <Form.Item name="custodian" label="Custodian" style={{ marginBottom: 6 }}>
              <Input placeholder="Mailbox owner email or name" />
            </Form.Item>
          </div>
          <Button type="primary" size="small" loading={busy === "create"} onClick={handleCreate}>
            Save account
          </Button>
        </Form>
      )}

      <Table<MailAccountRow>
        size="small"
        rowKey="id"
        pagination={false}
        loading={accounts.isPending}
        dataSource={accountList}
        locale={{ emptyText: "No mail accounts configured yet." }}
        columns={[
          {
            title: "Account",
            render: (_, r) => (
              <div>
                <strong>{r.name}</strong>{" "}
                <Tag>{r.kind === "imap" ? "IMAP" : "Graph"}</Tag>
                <div style={{ fontSize: 12, opacity: 0.75 }}>
                  {r.username || r.host} · folder: {r.default_folder}
                </div>
              </div>
            ),
          },
          {
            title: "Secret env var",
            render: (_, r) => (
              <Space size={4}>
                <code style={{ fontSize: 12 }}>{r.secret_env_var}</code>
                <Tag color={r.secret_configured ? "success" : "warning"}>
                  {r.secret_configured ? "set" : "missing"}
                </Tag>
              </Space>
            ),
          },
          {
            title: "Actions",
            align: "right",
            render: (_, r) => (
              <Space size={4}>
                <Button
                  size="small"
                  type={selectedAccountId === r.id ? "primary" : "default"}
                  icon={<MailOutlined />}
                  onClick={() => {
                    setSelectedAccountId(r.id);
                    setFolder(r.default_folder);
                    setPreview(null);
                    setSelectedIds([]);
                    setImportResult(null);
                  }}
                >
                  Select
                </Button>
                <Popconfirm title="Remove this mail account?" onConfirm={() => handleDelete(r.id)}>
                  <Button size="small" danger icon={<DeleteOutlined />} aria-label={`Delete ${r.name}`} />
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />

      {activeAccount && (
        <>
          <Divider style={{ margin: "12px 0" }} />
          <Typography.Text strong>
            Preview messages — {activeAccount.name}
          </Typography.Text>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8, marginBottom: 10 }}>
            <Input
              size="small"
              style={{ width: 140 }}
              placeholder="Folder"
              value={folder}
              onChange={(e) => setFolder(e.target.value)}
            />
            <Input
              size="small"
              style={{ width: 200 }}
              placeholder="Search query (optional)"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <Input
              size="small"
              style={{ width: 130 }}
              placeholder="Since YYYY-MM-DD"
              value={since}
              onChange={(e) => setSince(e.target.value)}
            />
            <InputNumber
              size="small"
              min={1}
              max={200}
              value={limit}
              onChange={(v) => setLimit(v ?? 50)}
              style={{ width: 80 }}
              aria-label="Preview limit"
            />
            <Button
              size="small"
              type="primary"
              icon={<SearchOutlined />}
              loading={busy === "preview"}
              onClick={() => handlePreview(activeAccount)}
            >
              Preview messages
            </Button>
          </div>

          {preview?.uidvalidity_changed && (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 8 }}
              title="IMAP UIDVALIDITY changed"
              description="The mail server reset UIDs for this folder. The local cursor was safely reset."
            />
          )}

          {preview && (
            <>
              <Table<PreviewMessage>
                size="small"
                rowKey="remote_id"
                pagination={{ pageSize: 8, hideOnSinglePage: true }}
                dataSource={preview.messages}
                rowSelection={{
                  selectedRowKeys: selectedIds,
                  onChange: (keys: Key[]) => setSelectedIds(keys.map(String)),
                }}
                columns={[
                  {
                    title: "Subject",
                    dataIndex: "subject",
                    render: (v) => v || <span className="muted">(no subject)</span>,
                  },
                  { title: "From", dataIndex: "sender", ellipsis: true },
                  {
                    title: "Sent",
                    dataIndex: "sent_at",
                    width: 110,
                    render: (v: string | null) => (v ? v.slice(0, 10) : "—"),
                  },
                  {
                    title: "Att.",
                    dataIndex: "has_attachments",
                    width: 55,
                    render: (v: boolean) => (v ? <Tag>Yes</Tag> : "—"),
                  },
                  {
                    title: "ID",
                    dataIndex: "remote_id",
                    width: 90,
                    ellipsis: true,
                    render: (v: string) => <span className="mono">{v}</span>,
                  },
                ]}
              />
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 10 }}>
                <Space>
                  <Typography.Text type="secondary">Import into:</Typography.Text>
                  <Select
                    size="small"
                    style={{ width: 260 }}
                    value={targetProceeding}
                    onChange={setTargetProceeding}
                    options={[
                      ...(proceedings.data ?? []).map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` })),
                      { value: INBOX, label: "Inbox — decide later" },
                    ]}
                  />
                </Space>
                <Button
                  type="primary"
                  size="small"
                  icon={<CloudDownloadOutlined />}
                  disabled={selectedIds.length === 0}
                  loading={busy === "import"}
                  onClick={handleImport}
                >
                  Import selected ({selectedIds.length})
                </Button>
              </div>
            </>
          )}

          {importResult && (
            <Alert
              style={{ marginTop: 10 }}
              type={importResult.errors.length ? "warning" : "success"}
              showIcon
              title={`Imported ${importResult.imported.length}, skipped ${importResult.skipped.length} duplicate(s)${
                importResult.errors.length ? `, ${importResult.errors.length} error(s)` : ""
              }`}
              description={
                importResult.imported.length > 0
                  ? `Labels: ${importResult.imported.map((r) => r.label).join(", ")}`
                  : undefined
              }
            />
          )}
        </>
      )}
    </Modal>
  );
}
