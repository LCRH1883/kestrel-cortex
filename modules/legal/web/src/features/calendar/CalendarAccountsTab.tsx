import { DeleteOutlined, DownloadOutlined, PlusOutlined, ReloadOutlined, SaveOutlined } from "@ant-design/icons";
import { Alert, Button, Checkbox, Form, Input, Select, Space, Table, Tag, Tooltip, Typography } from "antd";
import { useState } from "react";
import {
  allCasesIcsExportUrl,
  createCalendarAccount,
  deleteCalendarAccount,
  listAccountCalendars,
  syncAllCalendarAccount,
  testCalendarAccount,
  updateCalendarAccount,
  type CalendarAccountItem,
  type ExternalCalendarOption,
} from "./api";

interface Props {
  accounts: CalendarAccountItem[];
  onChanged: () => Promise<void>;
}

export function CalendarAccountsTab({ accounts, onChanged }: Props) {
  const [form] = Form.useForm();
  const [editing, setEditing] = useState<CalendarAccountItem | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [kind, setKind] = useState<"microsoft_graph" | "caldav">("microsoft_graph");
  const [calendars, setCalendars] = useState<ExternalCalendarOption[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  function openNew() {
    setEditing(null);
    setKind("microsoft_graph");
    setCalendars([]);
    setError(null);
    form.resetFields();
    form.setFieldsValue({
      kind: "microsoft_graph",
      include_court_dates: true,
      include_hearings: true,
      include_order_deadlines: true,
    });
    setShowForm(true);
  }

  function openEdit(acc: CalendarAccountItem) {
    setEditing(acc);
    setKind(acc.kind);
    setCalendars([]);
    setError(null);
    form.setFieldsValue({
      name: acc.name,
      kind: acc.kind,
      caldav_url: acc.caldav_url,
      username: acc.username,
      secret_env_var: acc.secret_env_var,
      shared_mailbox: acc.shared_mailbox,
      calendar_id: acc.calendar_id,
      calendar_name: acc.calendar_name,
      include_court_dates: acc.include_court_dates,
      include_hearings: acc.include_hearings,
      include_order_deadlines: acc.include_order_deadlines,
    });
    setShowForm(true);
  }

  async function handleLoadCalendars(acc: CalendarAccountItem) {
    setBusy("calendars");
    setError(null);
    try {
      const shared = (form.getFieldValue("shared_mailbox") as string | undefined) ?? acc.shared_mailbox;
      const res = await listAccountCalendars(acc.id, shared || undefined);
      setCalendars(res.calendars);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  async function handleSave(values: Record<string, unknown>) {
    setBusy("save");
    setError(null);
    try {
      const chosenId = String(values.calendar_id ?? "").trim();
      const matched = calendars.find((c) => c.id === chosenId);
      const payload = {
        ...values,
        calendar_id: chosenId,
        calendar_name: matched?.name || String(values.calendar_name ?? "").trim(),
      };
      if (editing) {
        await updateCalendarAccount(editing.id, payload);
      } else {
        await createCalendarAccount(payload);
      }
      setShowForm(false);
      setEditing(null);
      await onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  async function handleTest(acc: CalendarAccountItem) {
    setBusy(`test-${acc.id}`);
    setError(null);
    setNotice(null);
    try {
      const res = await testCalendarAccount(acc.id);
      setNotice(
        `Connection OK for "${acc.name}" — ${res.calendar_count} calendar(s) found (${res.editable_count} writable).`,
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  async function handleSyncAll(acc: CalendarAccountItem) {
    setBusy(`sync-all-${acc.id}`);
    setError(null);
    setNotice(null);
    try {
      const res = await syncAllCalendarAccount(acc.id, false);
      setNotice(
        `Synced ${res.cases_synced} active case(s) for "${acc.name}": ${res.created} created, ` +
          `${res.updated} updated, ${res.unchanged} unchanged, ${res.removed} removed` +
          (res.errors ? `, ${res.errors} error(s)` : "") +
          ".",
      );
      await onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  async function handleDelete(acc: CalendarAccountItem) {
    setBusy(`del-${acc.id}`);
    setError(null);
    try {
      await deleteCalendarAccount(acc.id);
      if (editing?.id === acc.id) {
        setShowForm(false);
        setEditing(null);
      }
      await onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div>
      {error && (
        <Alert type="error" showIcon closable onClose={() => setError(null)} title={error} style={{ marginBottom: 10 }} />
      )}
      {notice && (
        <Alert type="success" showIcon closable onClose={() => setNotice(null)} title={notice} style={{ marginBottom: 10 }} />
      )}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          Secrets stay in server environment variables (OAuth token with <code>Calendars.ReadWrite</code> for Graph, or
          app password for CalDAV).
        </Typography.Text>
        <Space size={6}>
          <Button size="small" icon={<DownloadOutlined />} href={allCasesIcsExportUrl()} target="_blank">
            Download all cases .ics
          </Button>
          <Button size="small" icon={<PlusOutlined />} onClick={() => (showForm ? setShowForm(false) : openNew())}>
            {showForm ? "Cancel" : "Add calendar account"}
          </Button>
        </Space>
      </div>

      {showForm && (
        <Form
          form={form}
          layout="vertical"
          size="small"
          onFinish={handleSave}
          style={{
            border: "1px solid var(--border)",
            borderRadius: 6,
            padding: 12,
            marginBottom: 12,
            background: "var(--surface-2)",
          }}
        >
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            <Form.Item name="name" label="Account label" rules={[{ required: true }]}>
              <Input placeholder="Calendar name" />
            </Form.Item>
            <Form.Item name="kind" label="Provider" rules={[{ required: true }]}>
              <Select
                disabled={Boolean(editing)}
                onChange={(v) => setKind(v)}
                options={[
                  { value: "microsoft_graph", label: "Microsoft 365 / Outlook (Graph)" },
                  { value: "caldav", label: "CalDAV (Apple iCloud / Fastmail / Nextcloud)" },
                ]}
              />
            </Form.Item>
            {kind === "caldav" && (
              <Form.Item name="caldav_url" label="CalDAV server / home URL" rules={[{ required: true }]}>
                <Input placeholder="CalDAV server URL" />
              </Form.Item>
            )}
            <Form.Item
              name="username"
              label={kind === "caldav" ? "CalDAV username / email" : "Account email (display)"}
              rules={kind === "caldav" ? [{ required: true }] : []}
            >
              <Input placeholder="Account email address" />
            </Form.Item>
            <Form.Item name="secret_env_var" label="Secret env var name" rules={[{ required: true }]}>
              <Input placeholder={kind === "caldav" ? "CALDAV_APP_PASSWORD" : "MS_GRAPH_CALENDAR_TOKEN"} />
            </Form.Item>
            {kind === "microsoft_graph" && (
              <Form.Item name="shared_mailbox" label="Shared mailbox (optional)">
                <Input placeholder="Calendar mailbox address" />
              </Form.Item>
            )}
          </div>

          <div style={{ display: "flex", gap: 8, alignItems: "flex-end", marginBottom: 8 }}>
            <Form.Item name="calendar_id" label="Default target calendar" style={{ flex: 1, marginBottom: 0 }}>
              {calendars.length > 0 ? (
                <Select
                  showSearch
                  allowClear
                  placeholder="Select a calendar to sync to"
                  options={calendars.map((c) => ({
                    value: c.id,
                    label: `${c.name}${c.is_default ? " (Default)" : ""}${!c.can_edit ? " [Read-only]" : ""}`,
                    disabled: !c.can_edit,
                  }))}
                />
              ) : (
                <Input placeholder="Save account first, then click Load calendars to pick from server" />
              )}
            </Form.Item>
            {editing && (
              <Button
                size="small"
                icon={<ReloadOutlined />}
                loading={busy === "calendars"}
                onClick={() => handleLoadCalendars(editing)}
              >
                Load calendars
              </Button>
            )}
          </div>

          <Space wrap style={{ marginBottom: 10 }}>
            <Form.Item name="include_court_dates" valuePropName="checked" style={{ marginBottom: 0 }}>
              <Checkbox>Sync Court &amp; Trial Dates</Checkbox>
            </Form.Item>
            <Form.Item name="include_hearings" valuePropName="checked" style={{ marginBottom: 0 }}>
              <Checkbox>Sync Application Hearings</Checkbox>
            </Form.Item>
            <Form.Item name="include_order_deadlines" valuePropName="checked" style={{ marginBottom: 0 }}>
              <Checkbox>Sync Order Compliance Deadlines</Checkbox>
            </Form.Item>
          </Space>

          <div>
            <Button type="primary" htmlType="submit" size="small" icon={<SaveOutlined />} loading={busy === "save"}>
              {editing ? "Save changes" : "Create account"}
            </Button>
          </div>
        </Form>
      )}

      <Table<CalendarAccountItem>
        size="small"
        rowKey="id"
        pagination={false}
        dataSource={accounts}
        locale={{ emptyText: "No calendar accounts configured yet. Add one or use .ics export." }}
        columns={[
          { title: "Account", dataIndex: "name" },
          {
            title: "Provider",
            render: (_, r) => <Tag>{r.kind === "microsoft_graph" ? "MS Graph" : "CalDAV"}</Tag>,
          },
          {
            title: "Default calendar",
            render: (_, r) =>
              r.calendar_name || r.calendar_id ? (
                <Tag color="blue">{r.calendar_name || r.calendar_id}</Tag>
              ) : (
                <Typography.Text type="secondary">Not selected</Typography.Text>
              ),
          },
          {
            title: "Secret",
            render: (_, r) => (
              <Tag color={r.secret_configured ? "green" : "orange"}>
                {r.secret_env_var} {r.secret_configured ? "OK" : "unset"}
              </Tag>
            ),
          },
          {
            title: "Last sync",
            render: (_, r) => (
              <Space size={4} direction="vertical" style={{ gap: 2 }}>
                <span className="num" style={{ fontSize: 12 }}>
                  {r.last_synced_at ? r.last_synced_at.slice(0, 16).replace("T", " ") : "Never"}
                </span>
                {r.last_error && (
                  <Tooltip title={r.last_error}>
                    <Tag color="red" style={{ margin: 0 }}>
                      Error
                    </Tag>
                  </Tooltip>
                )}
              </Space>
            ),
          },
          {
            title: "Actions",
            width: 260,
            render: (_, r) => (
              <Space size={4}>
                <Button size="small" loading={busy === `test-${r.id}`} onClick={() => handleTest(r)}>
                  Test
                </Button>
                <Button
                  size="small"
                  type="primary"
                  ghost
                  loading={busy === `sync-all-${r.id}`}
                  disabled={!r.calendar_id}
                  onClick={() => handleSyncAll(r)}
                >
                  Sync all cases
                </Button>
                <Button size="small" onClick={() => openEdit(r)}>
                  Edit
                </Button>
                <Button
                  size="small"
                  danger
                  icon={<DeleteOutlined />}
                  loading={busy === `del-${r.id}`}
                  onClick={() => handleDelete(r)}
                />
              </Space>
            ),
          },
        ]}
      />
    </div>
  );
}
