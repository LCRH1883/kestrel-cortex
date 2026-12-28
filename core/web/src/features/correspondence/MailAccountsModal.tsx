import { DeleteOutlined, EditOutlined, MailOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Form, Modal, Popconfirm, Table } from "antd";
import { useState, type ReactNode } from "react";
import { api, apiUrl, csrfHeader } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { StatusChip } from "@caseorg/ui/shell/parts";

import { GraphSignIn, startGraphSignIn, type SignInCode } from "./GraphSignIn";
import { MailAccountForm } from "./MailAccountForm";
import type { MailAccountRow } from "./mailAccountTypes";
import { MailPreview } from "./MailPreview";
import { useMailFolders } from "./useMailFolders";
import "./mailAccounts.css";

/** What an account is limited to, in words. */
function limits(r: MailAccountRow): string {
  const n = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : "s"}`;
  return [
    r.kind === "microsoft_graph" && r.allowed_folders.length > 0 && `${n(r.allowed_folders.length, "folder")} selected`,
    (r.sent_folders?.length ?? 0) > 0 && n(r.sent_folders.length, "sent mail folder"),
    r.kind === "imap" && r.allowed_folders.length > 0 && `Folders: ${r.allowed_folders.join(", ")}`,
    r.required_tags.length > 0 && `Tags: ${r.required_tags.join(", ")}`,
  ].filter(Boolean).join(" · ");
}

/**
 * Read-only IMAP & Microsoft Graph account manager with folder/tag rules and preview-before-import. Its home is
 * Settings → Mail accounts (`inline`); the window form remains for callers that still open it on top of a screen.
 */
export function MailAccountsModal({ code, open, onClose, inline = false }: {
  code: string;
  open: boolean;
  onClose: () => void;
  /** Shown in place (Settings) instead of in a window. */
  inline?: boolean;
}) {
  const queryClient = useQueryClient();
  const [formOpen, setFormOpen] = useState(false);
  const [advanced, setAdvanced] = useState(false);
  const [editingAccount, setEditingAccount] = useState<MailAccountRow | null>(null);
  const [signIn, setSignIn] = useState<{ account: MailAccountRow; code: SignInCode }>();
  const [form] = Form.useForm();
  const formMailbox = Form.useWatch<string>("shared_mailbox", form)?.trim() ?? "";
  /** `n` goes up each time an account is chosen, so its preview starts fresh. */
  const [selected, setSelected] = useState<{ id: number; n: number }>();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string>();
  const [notice, setNotice] = useState<string>();

  const accounts = useQuery({
    queryKey: ["correspondence", "mail-accounts"],
    queryFn: () => api<{ results: MailAccountRow[] }>("correspondence/accounts"),
    enabled: open,
  });
  const accountList = accounts.data?.results ?? [];
  const outlookRegistration = accountList.find((a) =>
    a.kind === "microsoft_graph" && a.graph_connected && !a.client_secret_configured && a.client_id,
  );
  const activeAccount = accountList.find((a) => a.id === selected?.id);
  const currentEditingAccount = accountList.find((a) => a.id === editingAccount?.id) ?? editingAccount;
  const editFolders = useMailFolders(currentEditingAccount, formMailbox, open && formOpen);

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
    setSelected((was) => ({ id: acc.id, n: (was?.n ?? 0) + 1 }));
    setError(undefined);
  }

  async function handleSaveAccount() {
    const values = await form.validateFields().catch(() => undefined);
    if (!values) return;
    const kind = editingAccount?.kind ?? values.kind ?? "microsoft_graph";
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
      if (selected?.id === id) setSelected(undefined);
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

  return (
    <MailAccountsFrame inline={inline} open={open} onClose={onClose}>
      <p className="mail-quiet">
        Read only. Connect a mailbox and choose its folders; imports arrive in{" "}
        <RefLink to="/correspondence/inbox" onClick={onClose}>Inbox → Mail</RefLink>, where you file them in a case.
      </p>
      {error && <Alert type="error" showIcon closable onClose={() => setError(undefined)} title={error} />}
      {notice && <Alert type="success" showIcon closable onClose={() => setNotice(undefined)} title={notice} />}

      <div className="mail-head">
        <h3>Configured accounts</h3>
        <Button icon={formOpen ? undefined : <PlusOutlined />}
          onClick={() => (formOpen ? (setFormOpen(false), setEditingAccount(null)) : openNewForm())}>
          {formOpen ? "Cancel" : "Add account"}
        </Button>
      </div>

      {formOpen && (
        <MailAccountForm form={form} editingAccount={editingAccount} currentEditingAccount={currentEditingAccount}
          outlookRegistration={outlookRegistration} editFolders={editFolders} advanced={advanced} setAdvanced={setAdvanced}
          saving={busy === "save"} onSave={() => void handleSaveAccount()} />
      )}

      <Table<MailAccountRow>
        rowKey="id"
        tableLayout="fixed"
        pagination={false}
        loading={accounts.isPending}
        dataSource={accountList}
        rowClassName={(r) => (r.id === selected?.id ? "mail-row-on" : "")}
        locale={{ emptyText: <span className="mail-quiet">No mail accounts configured yet.</span> }}
        columns={[
          {
            title: "Account",
            render: (_, r) => (
              <div className="mail-account">
                <strong>{r.name}</strong>
                <div className="mail-quiet">
                  {r.kind === "imap" ? "IMAP" : "Outlook"} · {r.username || r.host}
                  {r.kind === "imap" ? ` · folder: ${r.default_folder}` : ""}
                  {r.shared_mailbox ? ` · shared: ${r.shared_mailbox}` : ""}
                  {typeof r.archived_count === "number" ? ` · ${r.archived_count} archived` : ""}
                </div>
                {limits(r) && <div className="mail-quiet">{limits(r)}</div>}
              </div>
            ),
          },
          {
            title: "Connection",
            width: 180,
            render: (_, r) => r.client_secret_configured ? (
              <StatusChip tone="ok">Client secret saved</StatusChip>
            ) : r.kind === "microsoft_graph" && !r.secret_env_var ? (
              <div className="mail-stack">
                {r.graph_connected && <StatusChip tone="ok">Connected</StatusChip>}
                <Button size="small" loading={busy === `connect-${r.id}`} onClick={() => void connectOutlook(r)}>
                  {r.graph_connected ? "Reconnect" : "Connect Outlook"}
                </Button>
              </div>
            ) : (
              <StatusChip tone={r.secret_configured ? "ok" : "warn"} title={r.secret_env_var}>
                {r.secret_configured ? "Password set" : "Password missing"}
              </StatusChip>
            ),
          },
          {
            title: <span className="sr-only">Actions</span>,
            align: "right",
            width: 230,
            render: (_, r) => (
              <div className="mail-line mail-line--end">
                <Button size="small" loading={busy === `test-${r.id}`} onClick={() => handleTestConnection(r)}>Test</Button>
                <Button size="small" icon={<MailOutlined />} aria-pressed={selected?.id === r.id} onClick={() => selectAccount(r)}>Select</Button>
                <Button size="small" type="text" icon={<EditOutlined />} aria-label={`Edit ${r.name}`} onClick={() => openEditForm(r)} />
                <Popconfirm title="Remove this mail account?" onConfirm={() => handleDelete(r.id)}>
                  <Button size="small" type="text" danger icon={<DeleteOutlined />} aria-label={`Delete ${r.name}`} />
                </Popconfirm>
              </div>
            ),
          },
        ]}
      />

      {activeAccount && (
        <MailPreview key={`${activeAccount.id}:${selected?.n}`} code={code} account={activeAccount} onClose={onClose}
          setError={setError} setNotice={setNotice} />
      )}
      {signIn && (
        <GraphSignIn
          accountId={signIn.account.id}
          code={signIn.code}
          onClose={() => setSignIn(undefined)}
          onConnected={() => void outlookConnected(signIn.account)}
        />
      )}
    </MailAccountsFrame>
  );
}

/** A window, or the plain page area in Settings. */
function MailAccountsFrame({ inline, open, onClose, children }: { inline: boolean; open: boolean; onClose: () => void; children: ReactNode }) {
  if (inline) return <div className="mail-accounts">{children}</div>;
  return (
    <Modal open={open} title="Read-only mail accounts" onCancel={onClose} footer={<Button onClick={onClose}>Close</Button>} width={920} destroyOnHidden>
      <div className="mail-accounts">{children}</div>
    </Modal>
  );
}
