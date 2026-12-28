import { RecordTable } from "@caseorg/ui/lists/RecordTable";
import { DeleteOutlined, DownloadOutlined, EditOutlined, PlusOutlined, ReloadOutlined, SaveOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Checkbox, Form, Input, Select } from "antd";
import { useState } from "react";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { StatusChip } from "@caseorg/ui/shell/parts";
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
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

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
    <div className="cal-tab">
      {error && (
        <Alert type="error" showIcon closable onClose={() => setError(null)} title={error} />
      )}
      {notice && (
        <Alert type="success" showIcon closable onClose={() => setNotice(null)} title={notice} />
      )}
      <div className="cal-row">
        <p className="cal-quiet">
          Passwords stay in the server's own settings: an OAuth token with <code>Calendars.ReadWrite</code>, or a CalDAV app password.
        </p>
        <div className="cal-buttons">
          <Button icon={<DownloadOutlined aria-hidden />} href={allCasesIcsExportUrl()} download>Download all cases .ics</Button>
          <Button icon={showForm ? undefined : <PlusOutlined aria-hidden />} onClick={() => (showForm ? setShowForm(false) : openNew())}>
            {showForm ? "Cancel" : "Add calendar account"}
          </Button>
        </div>
      </div>

      {showForm && (
        <Form
          form={form}
          layout="vertical"
          onFinish={handleSave}
          className="cal-form"
        >
          <div className="cal-grid">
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

          <div className="cal-buttons">
            <Form.Item name="calendar_id" label="Default calendar" className="cal-grow">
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
                icon={<ReloadOutlined />}
                loading={busy === "calendars"}
                onClick={() => handleLoadCalendars(editing)}
              >
                Load calendars
              </Button>
            )}
          </div>

          <div className="cal-checks">
            <Form.Item name="include_court_dates" valuePropName="checked">
              <Checkbox>Sync court and trial dates</Checkbox>
            </Form.Item>
            <Form.Item name="include_hearings" valuePropName="checked">
              <Checkbox>Sync application hearings</Checkbox>
            </Form.Item>
            <Form.Item name="include_order_deadlines" valuePropName="checked">
              <Checkbox>Sync order deadlines</Checkbox>
            </Form.Item>
          </div>

          <div>
            <Button type="primary" htmlType="submit" icon={<SaveOutlined />} loading={busy === "save"}>
              {editing ? "Save changes" : "Create account"}
            </Button>
          </div>
        </Form>
      )}

      <RecordTable<CalendarAccountItem>
        listName="calendar accounts"
        fields={{ Provider: r => r.kind === "microsoft_graph" ? "Microsoft 365" : "CalDAV", "Default calendar": r => r.calendar_name || r.calendar_id, "Last sync": r => r.last_synced_at }}
        rowKey="id"
        pagination={false}
        dataSource={accounts}
        locale={{ emptyText: "No calendar accounts configured yet. Add one or use .ics export." }}
        columns={[
          { title: "Account", dataIndex: "name" },
          { title: "Provider", width: 130, render: (_, r) => (r.kind === "microsoft_graph" ? "Microsoft 365" : "CalDAV") },
          {
            title: "Default calendar",
            width: 170,
            render: (_, r) => r.calendar_name || r.calendar_id || <span className="cal-quiet">Not selected</span>,
          },
          {
            title: "Password",
            width: 100,
            render: (_, r) => (
              <StatusChip tone={r.secret_configured ? "ok" : "warn"} title={r.secret_env_var}>{r.secret_configured ? "Set" : "Not set"}</StatusChip>
            ),
          },
          {
            title: "Last sync",
            width: 170,
            render: (_, r) => (
              <>
                <span className="num">{r.last_synced_at ? formatDateTime(r.last_synced_at) : "Never"}</span>
                {r.last_error && <div><StatusChip tone="bad" title={r.last_error}>Error</StatusChip></div>}
              </>
            ),
          },
          {
            title: <span className="sr-only">Actions</span>,
            width: 190,
            render: (_, r) => (
              <div className="cal-buttons">
                <Button size="small" loading={busy === `sync-all-${r.id}`} disabled={!r.calendar_id} onClick={() => handleSyncAll(r)}>
                  Sync all cases
                </Button>
                <MoreMenu label={`More for ${r.name}`} items={[
                  { key: "test", label: "Test the connection", icon: <ReloadOutlined />, onSelect: () => void handleTest(r) },
                  { key: "edit", label: "Edit", icon: <EditOutlined />, onSelect: () => openEdit(r) },
                  { type: "divider" },
                  { key: "delete", label: "Delete", icon: <DeleteOutlined />, danger: true, onSelect: () => void handleDelete(r) },
                ]} />
              </div>
            ),
          },
        ]}
      />
    </div>
  );
}
