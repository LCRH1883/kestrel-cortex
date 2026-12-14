import {
  CloudDownloadOutlined,
  DeleteOutlined,
  EditOutlined,
  FolderOpenOutlined,
  MailOutlined,
  PlusOutlined,
  SearchOutlined,
} from "@ant-design/icons";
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
import { useEffect, useState } from "react";
import { api, apiUrl, csrfHeader, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";

import { GraphSignIn, startGraphSignIn, type SignInCode } from "./GraphSignIn";
import { mailFolderOptions, type MailFolderRow } from "./mailFolderOptions";
import { mailSyncRunsKey, useMailSyncRuns, type MailSyncRun } from "./mailSyncRuns";
import { SentFoldersField } from "./SentFoldersField";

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
  graph_connected: boolean;
  auto_sync: boolean;
  host: string;
  port: number;
  use_tls: boolean;
  username: string;
  secret_env_var: string;
  secret_configured: boolean;
  client_secret_configured: boolean;
  tenant_id: string;
  client_id: string;
  default_folder: string;
  shared_mailbox: string;
  allowed_folders: string[];
  /** Selected folders whose mail was sent by you (e.g. Sent Items). */
  sent_folders: string[];
  required_tags: string[];
  tag_match_mode: "any" | "all";
  auto_apply_tags: boolean;
  custodian: string;
  enabled: boolean;
  archived_count?: number;
  sync_states: SyncStateRow[];
}

interface FolderListResponse {
  account_id: number;
  shared_mailbox: string;
  allowed_folders: string[];
  folders: MailFolderRow[];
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
  tags: string[];
  already_archived?: boolean;
}

interface PreviewResponse {
  account_id: number;
  folder: string;
  shared_mailbox: string;
  applied_tags: string[];
  uidvalidity: number | null;
  uidvalidity_changed: boolean;
  archived_hidden_count?: number;
  next_cursor?: string;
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
  tags: string[];
}

interface ImportResponse {
  proceeding: string | null;
  account_id: number;
  folder: string;
  shared_mailbox: string;
  uidvalidity: number | null;
  uidvalidity_changed: boolean;
  imported: ImportEntry[];
  skipped: ImportEntry[];
  filtered_out: { remote_id: string; tags: string[]; detail: string }[];
  errors: { remote_id: string; detail: string }[];
}

function useMailFolders(account: MailAccountRow | null, mailbox: string, open: boolean) {
  const graph = account?.kind === "microsoft_graph";
  const savedMailbox = !graph || mailbox.toLowerCase() === account.shared_mailbox.toLowerCase();
  return useQuery({
    queryKey: ["correspondence", "mail-accounts", "folders", account?.id, mailbox],
    queryFn: ({ signal }) => {
      if (!account || !savedMailbox) throw new Error("Save the mailbox before loading its folders.");
      const qs = mailbox ? `?shared_mailbox=${encodeURIComponent(mailbox)}` : "";
      return api<FolderListResponse>(`correspondence/accounts/${account.id}/folders${qs}`, { signal });
    },
    enabled: open && graph && savedMailbox && account.enabled &&
      (account.graph_connected || account.client_secret_configured || account.secret_configured),
    retry: false,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });
}

/** Read-only IMAP & Microsoft Graph account manager with folder/tag rules and preview-before-import. */
export function MailAccountsModal({ code, open, onClose }: { code: string; open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [formOpen, setFormOpen] = useState(false);
  const [advanced, setAdvanced] = useState(false);
  const [editingAccount, setEditingAccount] = useState<MailAccountRow | null>(null);
  const [signIn, setSignIn] = useState<{ account: MailAccountRow; code: SignInCode }>();
  const [form] = Form.useForm();
  const kind = Form.useWatch("kind", form) ?? "microsoft_graph";
  const appSecret = Form.useWatch("client_secret", form);
  const formMailbox = Form.useWatch<string>("shared_mailbox", form)?.trim() ?? "";
  const usesApplicationCredentials = Boolean(appSecret || editingAccount?.client_secret_configured);

  const [selectedAccountId, setSelectedAccountId] = useState<number | null>(null);
  const [folder, setFolder] = useState("");
  const [sharedMailbox, setSharedMailbox] = useState("");
  const [filterTags, setFilterTags] = useState<string[]>([]);
  const [tagMatchMode, setTagMatchMode] = useState<"any" | "all">("any");
  const [query, setQuery] = useState("");
  const [since, setSince] = useState("");
  const [hideArchived, setHideArchived] = useState(true);
  const [limit, setLimit] = useState(50);
  const [targetProceeding, setTargetProceeding] = useState(code || INBOX);

  useEffect(() => {
    if (open) {
      setTargetProceeding(code || INBOX);
      setShowArchivedLedger(false);
      setArchivedRows([]);
    }
  }, [open, code]);

  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [importResult, setImportResult] = useState<ImportResponse | null>(null);
  const [showArchivedLedger, setShowArchivedLedger] = useState(false);
  const [archivedRows, setArchivedRows] = useState<
    {
      id: number;
      folder: string;
      remote_id: string;
      message_id_header: string;
      evidence_label: string;
      still_in_app: boolean;
      archived_at: string;
    }[]
  >([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string>();
  const [notice, setNotice] = useState<string>();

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
  const mailSyncRuns = useMailSyncRuns(open);
  const syncRun = mailSyncRuns.data?.results.find((run) => run.account_id === selectedAccountId);
  useEffect(() => {
    if (open && syncRun) {
      void queryClient.invalidateQueries({ queryKey: ["correspondence", "mail-accounts"], exact: true });
      void queryClient.invalidateQueries({ queryKey: ["inbox"] });
    }
  }, [open, queryClient, syncRun]);
  const outlookRegistration = accountList.find((a) =>
    a.kind === "microsoft_graph" && a.graph_connected && !a.client_secret_configured && a.client_id,
  );
  const activeAccount = accountList.find((a) => a.id === selectedAccountId) ?? null;
  const currentEditingAccount = accountList.find((a) => a.id === editingAccount?.id) ?? editingAccount;
  const previewFolders = useMailFolders(activeAccount, sharedMailbox.trim(), open);
  const editFolders = useMailFolders(currentEditingAccount, formMailbox, open && formOpen);
  const folders = previewFolders.data?.folders ?? [];

  function openNewForm() {
    setEditingAccount(null);
    setAdvanced(!outlookRegistration);
    form.resetFields();
    form.setFieldsValue({
      kind: "microsoft_graph",
      port: 993,
      use_tls: true,
      default_folder: "Inbox",
      tenant_id: outlookRegistration?.tenant_id ?? "",
      client_id: outlookRegistration?.client_id ?? "",
      shared_mailbox: "",
      allowed_folders: [],
      sent_folders: [],
      required_tags: [],
      tag_match_mode: "any",
      auto_apply_tags: true,
    });
    setFormOpen(true);
  }

  function openEditForm(acc: MailAccountRow) {
    setEditingAccount(acc);
    setAdvanced(acc.kind === "imap" || (!acc.graph_connected && !acc.client_secret_configured));
    form.setFieldsValue({
      name: acc.name,
      kind: acc.kind,
      host: acc.host,
      port: acc.port,
      use_tls: acc.use_tls,
      username: acc.username,
      secret_env_var: acc.secret_env_var,
      tenant_id: acc.tenant_id,
      client_id: acc.client_id,
      default_folder: acc.default_folder,
      shared_mailbox: acc.shared_mailbox,
      allowed_folders: acc.allowed_folders,
      sent_folders: acc.sent_folders ?? [],
      required_tags: acc.required_tags,
      tag_match_mode: acc.tag_match_mode,
      auto_apply_tags: acc.auto_apply_tags,
      auto_sync: acc.auto_sync,
      custodian: acc.custodian,
    });
    setFormOpen(true);
  }

  function selectAccount(acc: MailAccountRow) {
    setSelectedAccountId(acc.id);
    setFolder(acc.allowed_folders[0] || (acc.kind === "imap" ? acc.default_folder : ""));
    setSharedMailbox(acc.shared_mailbox || "");
    setFilterTags(acc.required_tags || []);
    setTagMatchMode(acc.tag_match_mode || "any");
    setPreview(null);
    setSelectedIds([]);
    setImportResult(null);
    setShowArchivedLedger(false);
    setArchivedRows([]);
    setError(undefined);
  }

  async function handleSaveAccount() {
    const values = await form.validateFields().catch(() => undefined);
    if (!values) return;
    setBusy("save");
    setError(undefined);
    try {
      let saved: MailAccountRow;
      if (editingAccount) {
        const { kind: _ignored, ...patchValues } = values;
        saved = await api<MailAccountRow>(`correspondence/accounts/${editingAccount.id}`, {
          method: "PATCH",
          body: JSON.stringify(patchValues),
        });
      } else {
        saved = await api<MailAccountRow>("correspondence/accounts", {
          method: "POST",
          body: JSON.stringify({
            ...values,
            kind,
            ...(kind === "microsoft_graph" && {
              tenant_id: values.tenant_id ?? outlookRegistration?.tenant_id ?? "",
              client_id: values.client_id ?? outlookRegistration?.client_id ?? "",
            }),
          }),
        });
      }
      const connectNow = !editingAccount && saved.kind === "microsoft_graph" && !saved.client_secret_configured && !saved.secret_env_var;
      form.resetFields();
      setFormOpen(false);
      setEditingAccount(null);
      selectAccount(saved);
      void queryClient.invalidateQueries({ queryKey: ["correspondence", "mail-accounts"] });
      if (connectNow) setSignIn({ account: saved, code: await startGraphSignIn(saved.id) });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function connectOutlook(account: MailAccountRow) {
    setBusy(`connect-${account.id}`);
    setError(undefined);
    try {
      setSignIn({ account, code: await startGraphSignIn(account.id) });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function outlookConnected(account: MailAccountRow) {
    setSignIn(undefined);
    const refreshed = await accounts.refetch();
    const connected = refreshed.data?.results.find((row) => row.id === account.id) ?? account;
    selectAccount(connected);
    if (!connected.allowed_folders.length) openEditForm(connected);
  }

  async function handleDelete(id: number) {
    setError(undefined);
    try {
      const res = await fetch(apiUrl(`correspondence/accounts/${id}`), {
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
      if (editingAccount?.id === id) {
        setEditingAccount(null);
        setFormOpen(false);
      }
      queryClient.invalidateQueries({ queryKey: ["correspondence", "mail-accounts"] });
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function handleTestConnection(acc: MailAccountRow) {
    setBusy(`test-${acc.id}`);
    setError(undefined);
    setNotice(undefined);
    try {
      const res = await api<{ ok: boolean; folder_count: number; shared_folder_count: number }>(
        `correspondence/accounts/${acc.id}/test`,
        { method: "POST", body: JSON.stringify({}) },
      );
      void queryClient.invalidateQueries({ queryKey: ["correspondence", "mail-accounts"] });
      setNotice(
        `Connection OK for "${acc.name}" — ${res.folder_count} folder(s) visible` +
          (res.shared_folder_count > 0 ? ` (${res.shared_folder_count} shared)` : "") +
          ".",
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function handleToggleArchivedLedger(acc: MailAccountRow) {
    if (showArchivedLedger) {
      setShowArchivedLedger(false);
      return;
    }
    setBusy("archived");
    setError(undefined);
    try {
      const res = await api<{
        items: {
          id: number;
          folder: string;
          remote_id: string;
          message_id_header: string;
          evidence_label: string;
          still_in_app: boolean;
          archived_at: string;
        }[];
      }>(
        `correspondence/accounts/${acc.id}/archived?limit=100`,
      );
      setArchivedRows(res.items);
      setShowArchivedLedger(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function handleSyncAllowedFolders(acc: MailAccountRow) {
    setBusy("sync-all");
    setError(undefined);
    setNotice(undefined);
    try {
      if (acc.kind === "microsoft_graph") {
        const run = await api<MailSyncRun>(`correspondence/accounts/${acc.id}/sync`, {
          method: "POST",
          body: JSON.stringify({ shared_mailbox: sharedMailbox.trim(), since: since.trim() }),
        });
        await queryClient.cancelQueries({ queryKey: mailSyncRunsKey });
        queryClient.setQueryData<{ results: MailSyncRun[] }>(mailSyncRunsKey, (previous) => ({
          results: [run, ...(previous?.results ?? []).filter((row) => row.account_id !== acc.id)],
        }));
        return;
      }
      const endpoint = code && acc.kind === "imap"
        ? `proceedings/${encodeURIComponent(code)}/correspondence/accounts/${acc.id}/sync-all`
        : `correspondence/accounts/${acc.id}/sync-all`;
      const res = await api<{
        folders_synced: number;
        imported_count: number;
        skipped_count: number;
        filtered_out_count: number;
        archived_hidden_count: number;
        error_count: number;
        folders: { folder: string; errors: { detail: string }[] }[];
      }>(endpoint, {
        method: "POST",
        body: JSON.stringify({
          shared_mailbox: sharedMailbox.trim(),
          since: since.trim(),
        }),
      });
      if (res.error_count) setError(res.folders.flatMap((row) => row.errors.map((e) => e.detail)).join(" "));
      setNotice(
        `Archive sync across ${res.folders_synced} folder(s): ${res.imported_count} imported, ` +
          `${res.archived_hidden_count + res.skipped_count} already archived` +
          (res.filtered_out_count ? `, ${res.filtered_out_count} filtered out` : "") +
          (res.error_count ? `, ${res.error_count} error(s)` : "") +
          ".",
      );
      queryClient.invalidateQueries({ queryKey: ["correspondence"] });
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
      queryClient.invalidateQueries({ queryKey: ["correspondence", "mail-accounts"] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function handlePreview(acc: MailAccountRow, cursor = "") {
    setBusy("preview");
    setError(undefined);
    setImportResult(null);
    setSelectedIds([]);
    try {
      const res = await api<PreviewResponse>(`correspondence/accounts/${acc.id}/preview`, {
        method: "POST",
        body: JSON.stringify({
          folder: folder.trim() || acc.default_folder,
          shared_mailbox: sharedMailbox.trim(),
          query: query.trim(),
          since: since.trim(),
          tags: filterTags,
          tag_match_mode: tagMatchMode,
          hide_archived: hideArchived,
          limit,
          cursor,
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
      const destination = activeAccount.kind === "imap" ? targetProceeding : INBOX;
      const endpoint =
        destination && destination !== INBOX
          ? `proceedings/${encodeURIComponent(destination)}/correspondence/accounts/${activeAccount.id}/import`
          : `correspondence/accounts/${activeAccount.id}/import`;
      const res = await api<ImportResponse>(endpoint, {
        method: "POST",
        body: JSON.stringify({
          folder: preview?.folder || folder.trim() || activeAccount.default_folder,
          shared_mailbox: sharedMailbox.trim(),
          tags: filterTags,
          tag_match_mode: tagMatchMode,
          remote_ids: selectedIds,
        }),
      });
      setImportResult(res);
      queryClient.invalidateQueries({ queryKey: ["correspondence"] });
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
      queryClient.invalidateQueries({ queryKey: ["evidence"] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const folderOptions = mailFolderOptions(
    folders, activeAccount?.allowed_folders ?? [], activeAccount?.kind === "microsoft_graph", false,
  );
  const formFolderOptions = mailFolderOptions(
    editFolders.data?.folders ?? [], editingAccount?.allowed_folders ?? [], kind === "microsoft_graph", true,
  );
  function folderPath(reference: string) {
    if (activeAccount?.kind !== "microsoft_graph") return reference;
    const prefix = activeAccount.shared_mailbox ? `${activeAccount.shared_mailbox}:` : "";
    const id = (reference.startsWith(prefix) ? reference.slice(prefix.length) : reference).replace(/^id:/, "");
    return folders.find((entry) => entry.id === id)?.path ?? "Outlook folder";
  }

  return (
    <Modal
      open={open}
      title="Read-only mail accounts"
      onCancel={onClose}
      footer={
        <Button onClick={onClose}>Close</Button>
      }
      width={920}
      destroyOnHidden
    >
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        title="Read-only mailbox connections"
        description={<>Connect an Outlook mailbox and choose its folders. Imports arrive in the{" "}
          <RefLink to="/correspondence/inbox" onClick={onClose}>Correspondence inbox</RefLink> for case assignment.</>}
      />

      {error && <Alert type="error" showIcon closable onClose={() => setError(undefined)} title={error} style={{ marginBottom: 12 }} />}
      {notice && <Alert type="success" showIcon closable onClose={() => setNotice(undefined)} title={notice} style={{ marginBottom: 12 }} />}

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
        <Typography.Text strong>Configured accounts</Typography.Text>
        <Button
          size="small"
          icon={<PlusOutlined />}
          onClick={() => (formOpen ? (setFormOpen(false), setEditingAccount(null)) : openNewForm())}
        >
          {formOpen ? "Cancel" : "Add account"}
        </Button>
      </div>

      {formOpen && (
        <Form
          form={form}
          layout="vertical"
          size="small"
          initialValues={{
            kind: "microsoft_graph",
            port: 993,
            use_tls: true,
            default_folder: "Inbox",
            shared_mailbox: "",
            allowed_folders: [],
            required_tags: [],
            tag_match_mode: "any",
            auto_apply_tags: true,
          }}
          style={{ background: "rgba(0,0,0,0.02)", padding: 12, borderRadius: 6, marginBottom: 12 }}
        >
          <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 8 }}>
            <Form.Item name="name" label="Display name" rules={[{ required: true }]} style={{ marginBottom: 6 }}>
              <Input placeholder="Mailbox name" />
            </Form.Item>
            <Form.Item name="kind" label="Connector type" hidden={!advanced} style={{ marginBottom: 6 }}>
              <Select
                disabled={Boolean(editingAccount)}
                onChange={(v) => {
                  form.setFieldValue("default_folder", v === "microsoft_graph" ? "Inbox" : "INBOX");
                  if (v === "microsoft_graph") form.setFieldValue("host", "graph.microsoft.com");
                }}
                options={[
                  { value: "imap", label: "IMAP (covers Gmail with app password)" },
                  { value: "microsoft_graph", label: "Microsoft Outlook" },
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
            <Form.Item name="username" label="Account email / username" hidden={!advanced} style={{ marginBottom: 6 }}>
              <Input placeholder="Account email address" />
            </Form.Item>
            {(kind === "imap" || editingAccount?.secret_env_var) && (
              <Form.Item
                name="secret_env_var"
                label={kind === "imap" ? "Password environment variable" : "Legacy token environment variable"}
                rules={[
                  { required: kind === "imap", message: "Enter an environment variable name" },
                  { pattern: /^[A-Za-z_][A-Za-z0-9_]*$/, message: "Use letters, digits, and underscores only" },
                ]}
                style={{ marginBottom: 6 }}
              >
                <Input placeholder={kind === "microsoft_graph" ? "MS_GRAPH_TOKEN" : "MAIL_IMAP_PASSWORD"} />
              </Form.Item>
            )}
            {kind === "microsoft_graph" && (
              <>
                <Form.Item name="tenant_id" label="Entra directory (tenant) ID" hidden={!advanced} style={{ marginBottom: 6 }}
                  rules={[{ required: usesApplicationCredentials }]}>
                  <Input placeholder="Directory (tenant) ID" />
                </Form.Item>
                <Form.Item name="client_id" label="Entra application (client) ID" hidden={!advanced}
                  rules={[{ required: !editingAccount?.secret_env_var }]} style={{ marginBottom: 6 }}>
                  <Input placeholder="Application (client) ID" />
                </Form.Item>
                {!editingAccount?.secret_env_var && (!editingAccount?.graph_connected || editingAccount.client_secret_configured) && (
                  <Form.Item
                    name="client_secret"
                    label="Entra client secret value"
                    hidden={!advanced}
                    preserve={false}
                    tooltip={editingAccount?.client_secret_configured
                      ? "Leave blank to keep the saved secret. Paste a new secret value to replace it."
                      : "Paste the Value from Entra Certificates & secrets to use application credentials. Leave blank to sign in with Microsoft."}
                    style={{ marginBottom: 6 }}
                  >
                    <Input.Password
                      autoComplete="new-password"
                      visibilityToggle={false}
                      placeholder={editingAccount?.client_secret_configured ? "Secret saved" : "Paste client secret value"}
                    />
                  </Form.Item>
                )}
              </>
            )}
            <Form.Item name="default_folder" label="Default folder" hidden={!advanced} style={{ marginBottom: 6 }}>
              <Input placeholder={kind === "microsoft_graph" ? "Inbox" : "INBOX"} />
            </Form.Item>
            <Form.Item
              name="shared_mailbox"
              label={kind === "microsoft_graph"
                ? (usesApplicationCredentials ? "Mailbox email address" : "Shared mailbox email (optional)")
                : "Shared folder prefix (optional)"}
              rules={kind === "microsoft_graph" ? [{ required: usesApplicationCredentials, type: "email" }] : []}
              tooltip={
                kind === "microsoft_graph"
                  ? "For Microsoft 365 shared mailboxes (requires Mail.Read.Shared or app Mail.Read)."
                  : "Optional IMAP shared namespace prefix, e.g. Shared/ or Other Users/."
              }
              style={{ marginBottom: 6 }}
            >
              <Input placeholder={kind === "microsoft_graph" ? "Shared mailbox address" : "Shared/"} />
            </Form.Item>
            {(editingAccount || kind === "imap") && <Form.Item
              name="allowed_folders"
              label={
                <Space size={6}>
                  <span>{kind === "microsoft_graph" ? "Selected folders" : "Allowed folders (optional)"}</span>
                  {editingAccount && (
                    <Button
                      type="link"
                      size="small"
                      style={{ padding: 0, height: "auto" }}
                      loading={editFolders.isFetching}
                      onClick={() => void editFolders.refetch()}
                    >
                      Load server folders
                    </Button>
                  )}
                </Space>
              }
              tooltip={kind === "microsoft_graph" ? "Select each folder individually, including any subfolders you want." : "If set, only emails in these folders can be previewed or saved."}
              validateStatus={editFolders.isError ? "error" : undefined}
              help={editFolders.error?.message}
              style={{ marginBottom: 6 }}
            >
              <Select
                mode={kind === "microsoft_graph" ? "multiple" : "tags"}
                tokenSeparators={kind === "imap" ? [","] : undefined}
                loading={editFolders.isFetching}
                showSearch={{ optionFilterProp: "label" }}
                maxTagTextLength={36}
                options={formFolderOptions}
                placeholder={kind === "microsoft_graph"
                  ? "Choose Outlook folders"
                  : "Leave empty for any folder, or add/pick folders"}
              />
            </Form.Item>}
            {(editingAccount || kind === "imap") && (
              <SentFoldersField
                key={editingAccount?.id ?? "new"}
                folders={editFolders.data?.folders ?? []}
                options={formFolderOptions}
                graph={kind === "microsoft_graph"}
              />
            )}
            {kind === "microsoft_graph" && (currentEditingAccount?.graph_connected || currentEditingAccount?.client_secret_configured) && (
              <Form.Item name="auto_sync" valuePropName="checked">
                <Checkbox>Sync selected folders automatically every 15 minutes</Checkbox>
              </Form.Item>
            )}
            <Form.Item
              name="required_tags"
              label="Required tags (optional)"
              hidden={!advanced}
              tooltip="If set, only emails with these Outlook categories (Graph) or IMAP keywords/labels can be saved."
              style={{ marginBottom: 6 }}
            >
              <Select
                mode="tags"
                tokenSeparators={[","]}
                placeholder="Comma-separated tags"
              />
            </Form.Item>
            <Form.Item name="tag_match_mode" label="Tag match rule" hidden={!advanced} style={{ marginBottom: 6 }}>
              <Select
                options={[
                  { value: "any", label: "Match any required tag" },
                  { value: "all", label: "Match all required tags" },
                ]}
              />
            </Form.Item>
            <Form.Item name="custodian" label="Custodian" hidden={!advanced} style={{ marginBottom: 6 }}>
              <Input placeholder="Mailbox owner email or name" />
            </Form.Item>
            <Form.Item name="auto_apply_tags" valuePropName="checked" hidden={!advanced} style={{ marginBottom: 6 }}>
              <Checkbox>Auto-apply email tags to imported items</Checkbox>
            </Form.Item>
          </div>
          <Space size={8} wrap>
            <Button type="primary" size="small" loading={busy === "save"} onClick={handleSaveAccount}>
              {editingAccount ? "Update account" : kind === "microsoft_graph" && !usesApplicationCredentials ? "Connect Outlook" : "Save account"}
            </Button>
            {(editingAccount || outlookRegistration) && kind === "microsoft_graph" && (
              <Button type="link" size="small" onClick={() => setAdvanced(!advanced)}>
                {advanced ? "Hide advanced settings" : "Advanced settings"}
              </Button>
            )}
          </Space>
        </Form>
      )}

      <Table<MailAccountRow>
        size="small"
        rowKey="id"
        tableLayout="fixed"
        scroll={{ x: 560 }}
        pagination={false}
        loading={accounts.isPending}
        dataSource={accountList}
        locale={{ emptyText: "No mail accounts configured yet." }}
        columns={[
          {
            title: "Account",
            render: (_, r) => (
              <div style={{ overflowWrap: "anywhere" }}>
                <strong>{r.name}</strong>{" "}
                <Tag>{r.kind === "imap" ? "IMAP" : "Graph"}</Tag>
                {r.shared_mailbox && <Tag color="blue">Shared: {r.shared_mailbox}</Tag>}
                <div style={{ fontSize: 12, opacity: 0.75 }}>
                  {r.username || r.host}{r.kind === "imap" ? ` · folder: ${r.default_folder}` : ""}
                  {typeof r.archived_count === "number" ? ` · ${r.archived_count} archived` : ""}
                </div>
                {(r.allowed_folders.length > 0 || r.required_tags.length > 0) && (
                  <div style={{ marginTop: 4, display: "flex", gap: 4, flexWrap: "wrap" }}>
                    {r.kind === "microsoft_graph" && r.allowed_folders.length > 0 && (
                      <Tag color="geekblue">
                        {r.allowed_folders.length} {r.allowed_folders.length === 1 ? "folder" : "folders"} selected
                      </Tag>
                    )}
                    {(r.sent_folders?.length ?? 0) > 0 && (
                      <Tag>
                        {r.sent_folders.length} sent mail {r.sent_folders.length === 1 ? "folder" : "folders"}
                      </Tag>
                    )}
                    {r.kind === "imap" && r.allowed_folders.map((f) => (
                      <Tag key={`f-${f}`} color="geekblue">
                        folder: {f}
                      </Tag>
                    ))}
                    {r.required_tags.map((t) => (
                      <Tag key={`t-${t}`} color="purple">
                        tag: {t}
                      </Tag>
                    ))}
                  </div>
                )}
              </div>
            ),
          },
          {
            title: "Connection",
            width: 172,
            render: (_, r) => r.client_secret_configured ? (
              <Tag>Client secret saved</Tag>
            ) : r.kind === "microsoft_graph" && !r.secret_env_var ? (
              <Space orientation="vertical" size={2}>
                {r.graph_connected && <Tag color="success">Microsoft connected</Tag>}
                <Button size="small" loading={busy === `connect-${r.id}`} onClick={() => void connectOutlook(r)}>
                  {r.graph_connected ? "Reconnect" : "Connect Outlook"}
                </Button>
              </Space>
            ) : (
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
            width: 170,
            render: (_, r) => (
              <Space size={4} wrap>
                <Button
                  size="small"
                  loading={busy === `test-${r.id}`}
                  onClick={() => handleTestConnection(r)}
                >
                  Test
                </Button>
                <Button
                  size="small"
                  type={selectedAccountId === r.id ? "primary" : "default"}
                  icon={<MailOutlined />}
                  onClick={() => selectAccount(r)}
                >
                  Select
                </Button>
                <Button
                  size="small"
                  icon={<EditOutlined />}
                  aria-label={`Edit ${r.name}`}
                  onClick={() => openEditForm(r)}
                />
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
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <Typography.Text strong>
              Preview messages — {activeAccount.name}
            </Typography.Text>
            <Space size={6} wrap>
              <Button
                size="small"
                icon={<FolderOpenOutlined />}
                loading={previewFolders.isFetching}
                onClick={() => void previewFolders.refetch()}
              >
                Load folders
              </Button>
              <Button
                size="small"
                loading={busy === "archived"}
                onClick={() => handleToggleArchivedLedger(activeAccount)}
              >
                {showArchivedLedger ? "Hide archive ledger" : `Archive ledger (${activeAccount.archived_count ?? 0})`}
              </Button>
              <Button
                size="small"
                type="primary"
                ghost
                icon={<CloudDownloadOutlined />}
                loading={busy === "sync-all"}
                disabled={activeAccount.kind === "microsoft_graph" &&
                  (!activeAccount.allowed_folders.length || syncRun?.status === "running")}
                onClick={() => handleSyncAllowedFolders(activeAccount)}
              >
                {activeAccount.kind === "microsoft_graph" ? "Sync selected folders" : "Sync allowed folders"}
              </Button>
            </Space>
          </div>
          {syncRun && (
            <Alert
              style={{ marginTop: 8 }}
              showIcon
              type={syncRun.status === "failed" ? "warning" : syncRun.status === "complete" ? "success" : "info"}
              title={syncRun.status === "running" ? "Outlook sync is running" : syncRun.status === "failed" ? "Outlook sync needs attention" : "Outlook sync complete"}
              description={
                <>
                  <div>{syncRun.folders_done} of {syncRun.folder_count} folders finished · {syncRun.imported_count} messages imported · {syncRun.skipped_count} already archived</div>
                  {syncRun.filtered_out_count > 0 && <div>{syncRun.filtered_out_count} messages excluded by tag filters</div>}
                  {syncRun.errors.length > 0 && <div>{Array.from(new Set(syncRun.errors)).join(" ")}</div>}
                  <RefLink to="/correspondence/inbox" onClick={onClose}>Open Correspondence inbox</RefLink>
                </>
              }
            />
          )}
          {previewFolders.isError && <Alert type="error" showIcon title={previewFolders.error.message} />}
          {activeAccount.sync_states.map((state) => {
            const displayName = folderPath(state.folder);
            return state.last_error ? (
              <Alert key={state.folder} type="warning" title={displayName} description={state.last_error} />
            ) : state.last_synced_at ? (
              <Typography.Text key={state.folder} type="secondary" style={{ display: "block" }}>
                {displayName} · Last synced {new Date(state.last_synced_at).toLocaleString()}
              </Typography.Text>
            ) : null;
          })}
          {showArchivedLedger && (
            <Table
              size="small"
              rowKey="id"
              pagination={{ pageSize: 5, hideOnSinglePage: true }}
              style={{ marginTop: 8, marginBottom: 8 }}
              dataSource={archivedRows}
              locale={{ emptyText: "No archived emails recorded for this account yet." }}
              columns={[
                { title: "Folder", dataIndex: "folder", width: 150, ellipsis: true, render: folderPath },
                {
                  title: "Evidence / Message-ID",
                  render: (_, r) => (
                    <span style={{ fontSize: 12 }}>
                      {r.evidence_label ? <strong>{r.evidence_label}</strong> : null}{" "}
                      <span style={{ opacity: 0.7 }}>{r.message_id_header || r.remote_id}</span>
                    </span>
                  ),
                },
                {
                  title: "Status",
                  width: 170,
                  render: (_, r) =>
                    r.still_in_app ? (
                      <Tag color="green">In app</Tag>
                    ) : (
                      <Tag color="default">Deleted locally · won&apos;t refetch</Tag>
                    ),
                },
                {
                  title: "Archived",
                  dataIndex: "archived_at",
                  width: 145,
                  render: (v: string) => <span className="num">{v.slice(0, 16).replace("T", " ")}</span>,
                },
              ]}
            />
          )}
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8, marginBottom: 8 }}>
            {folderOptions.length > 0 || activeAccount.kind === "microsoft_graph" ? (
              <Select
                size="small"
                showSearch={{ optionFilterProp: "label" }}
                style={{ width: 220 }}
                placeholder="Select folder"
                value={folder || undefined}
                onChange={(v) => setFolder(v)}
                options={folderOptions}
              />
            ) : (
              <Input
                size="small"
                style={{ width: 160 }}
                placeholder="Folder"
                value={folder}
                onChange={(e) => setFolder(e.target.value)}
              />
            )}
            {activeAccount.kind === "imap" && <Input
              size="small"
              style={{ width: 190 }}
              placeholder="Shared prefix (optional)"
              value={sharedMailbox}
              onChange={(e) => setSharedMailbox(e.target.value)}
            />}
            <Input
              size="small"
              style={{ width: 170 }}
              placeholder={activeAccount.kind === "microsoft_graph" ? "Search subject, sender or body" : "Search query (optional)"}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <Input
              size="small"
              style={{ width: 120 }}
              placeholder="Since YYYY-MM-DD"
              value={since}
              onChange={(e) => setSince(e.target.value)}
            />
            <InputNumber
              size="small"
              min={1}
              max={100}
              value={limit}
              onChange={(v) => setLimit(v ?? 50)}
              style={{ width: 70 }}
              aria-label="Preview limit"
            />
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginBottom: 10 }}>
            <Select
              size="small"
              mode="tags"
              tokenSeparators={[","]}
              style={{ minWidth: 260, flex: 1 }}
              placeholder="Filter by tags (Outlook categories / IMAP keywords)"
              value={filterTags}
              onChange={(vals) => setFilterTags(vals)}
            />
            <Select
              size="small"
              style={{ width: 130 }}
              value={tagMatchMode}
              onChange={(v) => setTagMatchMode(v)}
              options={[
                { value: "any", label: "Any tag" },
                { value: "all", label: "All tags" },
              ]}
            />
            <Checkbox checked={hideArchived} onChange={(e) => setHideArchived(e.target.checked)}>
              Hide already archived
            </Checkbox>
            <Button
              size="small"
              type="primary"
              icon={<SearchOutlined />}
              loading={busy === "preview"}
              disabled={activeAccount.kind === "microsoft_graph" && !folder}
              onClick={() => handlePreview(activeAccount)}
            >
              Preview messages
            </Button>
          </div>

          {preview && (preview.archived_hidden_count ?? 0) > 0 && (
            <Typography.Text type="secondary" style={{ display: "block", fontSize: 12, marginBottom: 6 }}>
              {preview.archived_hidden_count} previously archived message(s) hidden (never refetched).
            </Typography.Text>
          )}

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
                  getCheckboxProps: (record) => ({ disabled: Boolean(record.already_archived) }),
                }}
                columns={[
                  {
                    title: "Subject",
                    dataIndex: "subject",
                    render: (v, r) => (
                      <Space size={4}>
                        <span>{v || <span className="muted">(no subject)</span>}</span>
                        {r.already_archived && <Tag color="default">Archived</Tag>}
                      </Space>
                    ),
                  },
                  { title: "From", dataIndex: "sender", ellipsis: true },
                  {
                    title: "Tags",
                    dataIndex: "tags",
                    width: 150,
                    render: (tags: string[]) =>
                      tags?.length ? (
                        <Space size={2} wrap>
                          {tags.map((t) => (
                            <Tag key={t} color="purple">
                              {t}
                            </Tag>
                          ))}
                        </Space>
                      ) : (
                        "—"
                      ),
                  },
                  {
                    title: "Sent",
                    dataIndex: "sent_at",
                    width: 100,
                    render: (v: string | null) => (v ? v.slice(0, 10) : "—"),
                  },
                  {
                    title: "Att.",
                    dataIndex: "has_attachments",
                    width: 50,
                    render: (v: boolean) => (v ? <Tag>Yes</Tag> : "—"),
                  },
                  {
                    title: "ID",
                    dataIndex: "remote_id",
                    width: 85,
                    ellipsis: true,
                    render: (v: string) => <span className="mono">{v}</span>,
                  },
                ]}
              />
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 10 }}>
                {activeAccount.kind === "microsoft_graph" ? (
                  <RefLink to="/correspondence/inbox" onClick={onClose}>Correspondence inbox</RefLink>
                ) : (
                  <Space>
                    <Typography.Text type="secondary">Import into</Typography.Text>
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
                )}
                <Space>
                  {preview.next_cursor && (
                    <Button size="small" loading={busy === "preview"}
                      onClick={() => handlePreview(activeAccount, preview.next_cursor)}>
                      Next results
                    </Button>
                  )}
                  {preview.messages.some((m) => !m.already_archived) && (() => {
                    const selectableIds = preview.messages
                      .filter((m) => !m.already_archived)
                      .map((m) => m.remote_id);
                    const allSelected =
                      selectableIds.length > 0 && selectedIds.length === selectableIds.length;
                    return (
                      <Button
                        size="small"
                        onClick={() => setSelectedIds(allSelected ? [] : selectableIds)}
                      >
                        {allSelected
                          ? "Clear selection"
                          : `Select this page (${selectableIds.length})`}
                      </Button>
                    );
                  })()}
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
                </Space>
              </div>
            </>
          )}

          {importResult && (
            <Alert
              style={{ marginTop: 10 }}
              type={importResult.errors.length || importResult.filtered_out.length ? "warning" : "success"}
              showIcon
              title={`Imported ${importResult.imported.length}, skipped ${importResult.skipped.length} duplicate(s)${
                importResult.filtered_out.length
                  ? `, filtered out ${importResult.filtered_out.length} without required tag(s)`
                  : ""
              }${importResult.errors.length ? `, ${importResult.errors.length} error(s)` : ""}`}
              description={
                importResult.imported.length > 0
                  ? `Labels: ${importResult.imported.map((r) => r.label).join(", ")}`
                  : undefined
              }
            />
          )}
        </>
      )}
      {signIn && (
        <GraphSignIn
          accountId={signIn.account.id}
          code={signIn.code}
          onClose={() => setSignIn(undefined)}
          onConnected={() => void outlookConnected(signIn.account)}
        />
      )}
    </Modal>
  );
}
