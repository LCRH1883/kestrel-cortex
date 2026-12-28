import { Button, Checkbox, Form, Input, InputNumber, Select, type FormInstance } from "antd";
import type { MailAccountRow } from "./mailAccountTypes";
import { mailFolderOptions } from "./mailFolderOptions";
import { SentFoldersField } from "./SentFoldersField";
import type { useMailFolders } from "./useMailFolders";

/** Add or change a mail account. The rarely needed fields wait behind "Advanced settings". */
export function MailAccountForm({ form, editingAccount, currentEditingAccount, outlookRegistration, editFolders, advanced, setAdvanced, saving, onSave }: {
  form: FormInstance;
  editingAccount: MailAccountRow | null;
  /** The same account as the server has it now (it may have connected since the form opened). */
  currentEditingAccount: MailAccountRow | null;
  /** An account whose Microsoft registration a new one can reuse. */
  outlookRegistration: MailAccountRow | undefined;
  editFolders: ReturnType<typeof useMailFolders>;
  advanced: boolean;
  setAdvanced: (on: boolean) => void;
  saving: boolean;
  onSave: () => void;
}) {
  const kind = Form.useWatch("kind", form) ?? "microsoft_graph";
  const appSecret = Form.useWatch("client_secret", form);
  const usesApplicationCredentials = Boolean(appSecret || editingAccount?.client_secret_configured);
  const formFolderOptions = mailFolderOptions(
    editFolders.data?.folders ?? [], editingAccount?.allowed_folders ?? [], kind === "microsoft_graph", true,
  );
  return (
    <Form
      form={form}
      layout="vertical"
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
      className="mail-form"
    >
      <div className="mail-form-grid">
        <Form.Item name="name" label="Display name" rules={[{ required: true }]}>
          <Input placeholder="Mailbox name" />
        </Form.Item>
        <Form.Item name="kind" label="Connector type" hidden={!advanced}>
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
            >
              <Input placeholder="imap.gmail.com" />
            </Form.Item>
            <div className="mail-line">
              <Form.Item name="port" label="Port">
                <InputNumber min={1} max={65535} className="mail-port" />
              </Form.Item>
              <Form.Item name="use_tls" valuePropName="checked" label=" ">
                <Checkbox>TLS / SSL</Checkbox>
              </Form.Item>
            </div>
          </>
        )}
        <Form.Item name="username" label="Account email / username" hidden={!advanced}>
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
          >
            <Input placeholder={kind === "microsoft_graph" ? "MS_GRAPH_TOKEN" : "MAIL_IMAP_PASSWORD"} />
          </Form.Item>
        )}
        {kind === "microsoft_graph" && (
          <>
            <Form.Item name="tenant_id" label="Entra directory (tenant) ID" hidden={!advanced}
              rules={[{ required: usesApplicationCredentials }]}>
              <Input placeholder="Directory (tenant) ID" />
            </Form.Item>
            <Form.Item name="client_id" label="Entra application (client) ID" hidden={!advanced}
              rules={[{ required: !editingAccount?.secret_env_var }]}>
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
        <Form.Item name="default_folder" label="Default folder" hidden={!advanced}>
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
        >
          <Input placeholder={kind === "microsoft_graph" ? "Shared mailbox address" : "Shared/"} />
        </Form.Item>
        {(editingAccount || kind === "imap") && <Form.Item
          name="allowed_folders"
          label={
            <span className="mail-line">
              <span>{kind === "microsoft_graph" ? "Selected folders" : "Allowed folders (optional)"}</span>
              {editingAccount && (
                <Button
                  type="link"
                  className="mail-inline-button"
                  loading={editFolders.isFetching}
                  onClick={() => void editFolders.refetch()}
                >
                  Load server folders
                </Button>
              )}
            </span>
          }
          tooltip={kind === "microsoft_graph" ? "Select each folder individually, including any subfolders you want." : "If set, only emails in these folders can be previewed or saved."}
          validateStatus={editFolders.isError ? "error" : undefined}
          help={editFolders.error?.message}
        >
          <Select aria-label="Folders to read"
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
        >
          <Select
            mode="tags"
            tokenSeparators={[","]}
            placeholder="Comma-separated tags"
          />
        </Form.Item>
        <Form.Item name="tag_match_mode" label="Tag match rule" hidden={!advanced}>
          <Select
            options={[
              { value: "any", label: "Match any required tag" },
              { value: "all", label: "Match all required tags" },
            ]}
          />
        </Form.Item>
        <Form.Item name="custodian" label="Custodian" hidden={!advanced}>
          <Input placeholder="Mailbox owner email or name" />
        </Form.Item>
        <Form.Item name="auto_apply_tags" valuePropName="checked" hidden={!advanced}>
          <Checkbox>Auto-apply email tags to imported items</Checkbox>
        </Form.Item>
      </div>
      <div className="mail-line">
        <Button type="primary" loading={saving} onClick={onSave}>
          {editingAccount ? "Update account" : kind === "microsoft_graph" && !usesApplicationCredentials ? "Connect Outlook" : "Save account"}
        </Button>
        {(editingAccount || outlookRegistration) && kind === "microsoft_graph" && (
          <Button type="link" onClick={() => setAdvanced(!advanced)}>
            {advanced ? "Hide advanced settings" : "Advanced settings"}
          </Button>
        )}
      </div>
    </Form>
  );
}
