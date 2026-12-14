import {
  CalendarOutlined,
  CloudUploadOutlined,
  DeleteOutlined,
  DownloadOutlined,
  PlusOutlined,
  ReloadOutlined,
} from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  Button,
  Checkbox,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Typography,
} from "antd";
import { useEffect, useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl } from "@caseorg/ui/links/urls";
import {
  COURT_DATE_KIND_OPTIONS,
  COURT_DATE_STATUS_OPTIONS,
  clearProceedingCalendarTarget,
  createCourtDate,
  deleteCourtDate,
  getProceedingCalendarTargets,
  icsExportUrl,
  listAccountCalendars,
  listCalendarAccounts,
  listCourtDates,
  previewProceedingCalendar,
  setProceedingCalendarTarget,
  syncProceedingCalendar,
  updateCourtDate,
  type CalendarPreviewEvent,
  type CalendarSyncResponse,
  type CourtDateItem,
  type ExternalCalendarOption,
} from "./api";
import { CalendarAccountsTab } from "./CalendarAccountsTab";

interface Props {
  code: string;
  open: boolean;
  onClose: () => void;
}

function toLocalInput(iso: string | null | undefined): string {
  if (!iso) return "";
  return iso.slice(0, 16);
}

export function CourtCalendarModal({ code, open, onClose }: Props) {
  const qc = useQueryClient();
  const [dateForm] = Form.useForm();
  const [editingDate, setEditingDate] = useState<CourtDateItem | null>(null);
  const [showDateForm, setShowDateForm] = useState(false);

  const [selectedAccountId, setSelectedAccountId] = useState<number | null>(null);
  const [externalCalendars, setExternalCalendars] = useState<ExternalCalendarOption[]>([]);
  const [pickedCalendarId, setPickedCalendarId] = useState<string>("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [syncResult, setSyncResult] = useState<CalendarSyncResponse | null>(null);

  const datesQuery = useQuery({
    queryKey: ["court-dates", code],
    queryFn: () => listCourtDates(code),
    enabled: open && Boolean(code),
  });

  const accountsQuery = useQuery({
    queryKey: ["calendar-accounts"],
    queryFn: listCalendarAccounts,
    enabled: open,
  });

  const targetsQuery = useQuery({
    queryKey: ["calendar-targets", code],
    queryFn: () => getProceedingCalendarTargets(code),
    enabled: open && Boolean(code),
  });

  const accounts = accountsQuery.data?.accounts ?? [];
  const activeAccount =
    accounts.find((a) => a.id === selectedAccountId) ?? accounts[0] ?? null;

  useEffect(() => {
    if (!selectedAccountId && accounts.length > 0) {
      setSelectedAccountId(accounts[0].id);
    }
  }, [accounts, selectedAccountId]);

  const previewQuery = useQuery({
    queryKey: ["calendar-preview", code, activeAccount?.id ?? null],
    queryFn: () => previewProceedingCalendar(code, activeAccount?.id),
    enabled: open && Boolean(code),
  });

  const currentTarget = (targetsQuery.data?.targets ?? []).find(
    (t) => activeAccount && t.account_id === activeAccount.id,
  );

  useEffect(() => {
    if (currentTarget) {
      setPickedCalendarId(currentTarget.calendar_id);
    } else if (activeAccount) {
      setPickedCalendarId(activeAccount.calendar_id || "");
    } else {
      setPickedCalendarId("");
    }
  }, [currentTarget, activeAccount]);

  async function refreshAll() {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["court-dates", code] }),
      qc.invalidateQueries({ queryKey: ["calendar-accounts"] }),
      qc.invalidateQueries({ queryKey: ["calendar-targets", code] }),
      qc.invalidateQueries({ queryKey: ["calendar-preview", code] }),
    ]);
  }

  function openNewDate() {
    setEditingDate(null);
    dateForm.resetFields();
    dateForm.setFieldsValue({
      kind: "trial",
      status: "scheduled",
      all_day: false,
      reminder_minutes: 60,
    });
    setShowDateForm(true);
  }

  function openEditDate(cd: CourtDateItem) {
    setEditingDate(cd);
    dateForm.setFieldsValue({
      kind: cd.kind,
      title: cd.title,
      status: cd.status,
      start_at: toLocalInput(cd.start_at),
      end_at: toLocalInput(cd.end_at),
      all_day: cd.all_day,
      location: cd.location,
      judicial_officer: cd.judicial_officer,
      reminder_minutes: cd.reminder_minutes,
      court_notes: cd.court_notes,
    });
    setShowDateForm(true);
  }

  async function handleSaveDate(values: Record<string, unknown>) {
    setBusy("save-date");
    setError(null);
    try {
      const payload = {
        ...values,
        end_at: values.end_at || null,
      };
      if (editingDate) {
        await updateCourtDate(code, editingDate.id, payload);
      } else {
        await createCourtDate(code, payload);
      }
      setShowDateForm(false);
      setEditingDate(null);
      await refreshAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  async function handleDeleteDate(id: number) {
    setBusy(`del-date-${id}`);
    setError(null);
    try {
      await deleteCourtDate(code, id);
      await refreshAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  async function handleLoadCalendars() {
    if (!activeAccount) return;
    setBusy("load-cals");
    setError(null);
    try {
      const res = await listAccountCalendars(activeAccount.id);
      setExternalCalendars(res.calendars);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  async function handleSaveCaseOverride() {
    if (!activeAccount || !pickedCalendarId.trim()) return;
    setBusy("save-override");
    setError(null);
    try {
      const matched = externalCalendars.find((c) => c.id === pickedCalendarId.trim());
      await setProceedingCalendarTarget(code, {
        account_id: activeAccount.id,
        calendar_id: pickedCalendarId.trim(),
        calendar_name: matched?.name || pickedCalendarId.trim(),
        enabled: true,
      });
      await refreshAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  async function handleClearCaseOverride() {
    if (!activeAccount) return;
    setBusy("clear-override");
    setError(null);
    try {
      await clearProceedingCalendarTarget(code, activeAccount.id);
      await refreshAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  async function handleTogglePauseCase() {
    if (!activeAccount) return;
    const isCurrentlyPaused = currentTarget?.enabled === false;
    setBusy("toggle-pause");
    setError(null);
    try {
      if (isCurrentlyPaused) {
        if (currentTarget?.calendar_id) {
          await setProceedingCalendarTarget(code, {
            account_id: activeAccount.id,
            calendar_id: currentTarget.calendar_id,
            calendar_name: currentTarget.calendar_name,
            enabled: true,
          });
        } else {
          await clearProceedingCalendarTarget(code, activeAccount.id);
        }
      } else {
        await setProceedingCalendarTarget(code, {
          account_id: activeAccount.id,
          calendar_id: currentTarget?.calendar_id || "",
          calendar_name: currentTarget?.calendar_name || "",
          enabled: false,
        });
      }
      await refreshAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  async function handleSync(dryRun = false) {
    if (!activeAccount) return;
    setBusy(dryRun ? "dry-run" : "sync");
    setError(null);
    setSyncResult(null);
    try {
      const res = await syncProceedingCalendar(code, {
        account_id: activeAccount.id,
        calendar_id: pickedCalendarId.trim() || undefined,
        dry_run: dryRun,
      });
      setSyncResult(res);
      if (!dryRun) {
        await refreshAll();
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width={860}
      title={
        <Space>
          <CalendarOutlined />
          <span>Court &amp; Trial Dates — Calendar Sync ({code})</span>
        </Space>
      }
    >
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        title="Court & trial dates only (one-way push — never evidence or privileged notes)"
        description="Syncs scheduled trials, pre-trial conferences, application hearings, and court-ordered deadlines to the calendar you choose. Evidence, correspondence, and factual chronology are never synced."
      />

      {error && (
        <Alert
          type="error"
          showIcon
          closable
          onClose={() => setError(null)}
          title={error}
          style={{ marginBottom: 12 }}
        />
      )}

      <Tabs
        items={[
          {
            key: "sync",
            label: "Sync to Calendar",
            children: (
              <div>
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "1fr 1fr",
                    gap: 10,
                    padding: 10,
                    border: "1px solid var(--border)",
                    borderRadius: 6,
                    background: "var(--surface-2)",
                    marginBottom: 12,
                  }}
                >
                  <div>
                    <Typography.Text strong style={{ display: "block", marginBottom: 4, fontSize: 12 }}>
                      Calendar account
                    </Typography.Text>
                    <Select
                      size="small"
                      style={{ width: "100%" }}
                      placeholder="Configure an account in the Accounts tab"
                      value={activeAccount?.id}
                      onChange={(id) => {
                        setSelectedAccountId(id);
                        setExternalCalendars([]);
                        setSyncResult(null);
                      }}
                      options={accounts.map((a) => ({
                        value: a.id,
                        label: `${a.name} (${a.kind === "microsoft_graph" ? "MS Graph" : "CalDAV"})`,
                      }))}
                    />
                  </div>
                  <div>
                    <Typography.Text strong style={{ display: "block", marginBottom: 4, fontSize: 12 }}>
                      Target calendar for {code}{" "}
                      {currentTarget ? (
                        <Tag color="purple">Case override</Tag>
                      ) : (
                        <Tag>Account default</Tag>
                      )}
                    </Typography.Text>
                    <Space.Compact style={{ width: "100%" }}>
                      {externalCalendars.length > 0 ? (
                        <Select
                          size="small"
                          style={{ flex: 1 }}
                          showSearch
                          value={pickedCalendarId || undefined}
                          onChange={(v) => setPickedCalendarId(v)}
                          placeholder="Choose a calendar"
                          options={externalCalendars.map((c) => ({
                            value: c.id,
                            label: `${c.name}${c.is_default ? " (Default)" : ""}${!c.can_edit ? " [Read-only]" : ""}`,
                            disabled: !c.can_edit,
                          }))}
                        />
                      ) : (
                        <Input
                          size="small"
                          value={pickedCalendarId}
                          onChange={(e) => setPickedCalendarId(e.target.value)}
                          placeholder="Click Load calendars to choose"
                        />
                      )}
                      <Button
                        size="small"
                        icon={<ReloadOutlined />}
                        disabled={!activeAccount}
                        loading={busy === "load-cals"}
                        onClick={handleLoadCalendars}
                      >
                        Load calendars
                      </Button>
                    </Space.Compact>
                  </div>
                </div>

                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    flexWrap: "wrap",
                    gap: 8,
                    marginBottom: 10,
                  }}
                >
                  <Space size={6}>
                    <Button
                      size="small"
                      disabled={!activeAccount || !pickedCalendarId.trim()}
                      loading={busy === "save-override"}
                      onClick={handleSaveCaseOverride}
                    >
                      Save as {code} calendar
                    </Button>
                    {currentTarget && (
                      <Button
                        size="small"
                        loading={busy === "clear-override"}
                        onClick={handleClearCaseOverride}
                      >
                        Use account default
                      </Button>
                    )}
                    {activeAccount && (
                      <Button
                        size="small"
                        danger={currentTarget?.enabled !== false}
                        loading={busy === "toggle-pause"}
                        onClick={handleTogglePauseCase}
                      >
                        {currentTarget?.enabled === false ? `Resume ${code} sync` : `Pause ${code} sync`}
                      </Button>
                    )}
                  </Space>
                  <Space size={6}>
                    <Button
                      size="small"
                      icon={<DownloadOutlined />}
                      href={icsExportUrl(code)}
                      target="_blank"
                    >
                      Download .ics
                    </Button>
                    <Button
                      size="small"
                      disabled={!activeAccount || !pickedCalendarId.trim()}
                      loading={busy === "dry-run"}
                      onClick={() => handleSync(true)}
                    >
                      Dry-run
                    </Button>
                    <Button
                      size="small"
                      type="primary"
                      icon={<CloudUploadOutlined />}
                      disabled={!activeAccount || !pickedCalendarId.trim()}
                      loading={busy === "sync"}
                      onClick={() => handleSync(false)}
                    >
                      Sync now
                    </Button>
                  </Space>
                </div>

                {currentTarget?.enabled === false && (
                  <Alert
                    type="warning"
                    showIcon
                    style={{ marginBottom: 10 }}
                    title={`Calendar sync is paused for ${code} on "${activeAccount?.name}". "Sync all cases" will skip this case until resumed.`}
                  />
                )}

                {syncResult && (
                  <Alert
                    type={syncResult.errors.length > 0 ? "warning" : syncResult.dry_run ? "info" : "success"}
                    showIcon
                    style={{ marginBottom: 10 }}
                    title={`${syncResult.dry_run ? "Dry-run preview" : "Synced"} for ${syncResult.calendar_name || syncResult.calendar_id}: ${syncResult.created.length} to create, ${syncResult.updated.length} to update, ${syncResult.unchanged.length} unchanged, ${syncResult.removed.length} to remove`}
                    description={
                      syncResult.errors.length > 0
                        ? syncResult.errors.map((e) => e.error).join("; ")
                        : undefined
                    }
                  />
                )}

                <Table<CalendarPreviewEvent>
                  size="small"
                  rowKey="uid"
                  loading={previewQuery.isPending}
                  pagination={{ pageSize: 8, hideOnSinglePage: true }}
                  dataSource={previewQuery.data?.events ?? []}
                  locale={{
                    emptyText:
                      "No scheduled court/trial dates, application hearings, or order deadlines to sync yet.",
                  }}
                  columns={[
                    {
                      title: "Date",
                      dataIndex: "start_at",
                      width: 155,
                      render: (v: string, r) => (
                        <span className="num">{r.all_day ? v.slice(0, 10) : v.slice(0, 16).replace("T", " ")}</span>
                      ),
                    },
                    { title: "Event", dataIndex: "summary" },
                    {
                      title: "Source",
                      dataIndex: "source_kind",
                      width: 120,
                      render: (v: string) => (
                        <Tag color={v === "court_date" ? "blue" : v === "hearing" ? "cyan" : "gold"}>
                          {v === "court_date" ? "Court / Trial" : v === "hearing" ? "Hearing" : "Order due"}
                        </Tag>
                      ),
                    },
                    {
                      title: "Sync status",
                      dataIndex: "sync_state",
                      width: 110,
                      render: (v: string) => (
                        <Tag color={v === "synced" ? "green" : v === "needs_update" ? "orange" : "default"}>
                          {v === "synced" ? "Synced" : v === "needs_update" ? "Update" : "Pending"}
                        </Tag>
                      ),
                    },
                  ]}
                />
              </div>
            ),
          },
          {
            key: "dates",
            label: `Court & Trial Dates (${datesQuery.data?.court_dates.length ?? 0})`,
            children: (
              <div>
                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    Record trial dates, pre-trial conferences, case planning conferences, and court deadlines.
                  </Typography.Text>
                  <Button
                    size="small"
                    type="primary"
                    icon={<PlusOutlined />}
                    onClick={() => (showDateForm ? setShowDateForm(false) : openNewDate())}
                  >
                    {showDateForm ? "Cancel" : "Add court / trial date"}
                  </Button>
                </div>

                {showDateForm && (
                  <Form
                    form={dateForm}
                    layout="vertical"
                    size="small"
                    onFinish={handleSaveDate}
                    style={{
                      border: "1px solid var(--border)",
                      borderRadius: 6,
                      padding: 12,
                      marginBottom: 12,
                      background: "var(--surface-2)",
                    }}
                  >
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8 }}>
                      <Form.Item name="kind" label="Type" rules={[{ required: true }]}>
                        <Select options={COURT_DATE_KIND_OPTIONS} />
                      </Form.Item>
                      <Form.Item name="title" label="Title" rules={[{ required: true }]}>
                        <Input placeholder="Hearing type and duration" />
                      </Form.Item>
                      <Form.Item name="status" label="Status" rules={[{ required: true }]}>
                        <Select options={COURT_DATE_STATUS_OPTIONS} />
                      </Form.Item>
                      <Form.Item name="start_at" label="Start date & time" rules={[{ required: true }]}>
                        <Input type="datetime-local" />
                      </Form.Item>
                      <Form.Item name="end_at" label="End date & time (optional)">
                        <Input type="datetime-local" />
                      </Form.Item>
                      <Form.Item name="reminder_minutes" label="Reminder (minutes before)">
                        <InputNumber min={0} max={40320} style={{ width: "100%" }} />
                      </Form.Item>
                      <Form.Item name="location" label="Courthouse / courtroom">
                        <Input placeholder="Courthouse and courtroom" />
                      </Form.Item>
                      <Form.Item name="judicial_officer" label="Judicial officer">
                        <Input placeholder="Justice ..." />
                      </Form.Item>
                      <Form.Item name="all_day" valuePropName="checked" label="All-day event">
                        <Checkbox>All-day</Checkbox>
                      </Form.Item>
                    </div>
                    <Form.Item name="court_notes" label="Court-safe logistical notes (dial-in, filing desk)">
                      <Input.TextArea rows={2} placeholder="Logistical info only (no privileged notes)" />
                    </Form.Item>
                    <Button type="primary" htmlType="submit" size="small" loading={busy === "save-date"}>
                      {editingDate ? "Save changes" : "Add date"}
                    </Button>
                  </Form>
                )}

                <Table<CourtDateItem>
                  size="small"
                  rowKey="id"
                  pagination={{ pageSize: 8, hideOnSinglePage: true }}
                  dataSource={datesQuery.data?.court_dates ?? []}
                  locale={{ emptyText: "No court or trial dates recorded for this case yet." }}
                  columns={[
                    {
                      title: "Start",
                      dataIndex: "start_at",
                      width: 150,
                      render: (v: string, r) => (
                        <span className="num">{r.all_day ? v.slice(0, 10) : v.slice(0, 16).replace("T", " ")}</span>
                      ),
                    },
                    { title: "Type", dataIndex: "kind_label", width: 170 },
                    {
                      title: "Title",
                      dataIndex: "title",
                      render: (v: string, r) => (
                        <>
                          {v}
                          {r.source_label && (
                            <div className="muted" style={{ fontSize: 12 }}>
                              From{" "}
                              <RefLink to={correspondenceUrl(code, r.source_label)} title="Open where this date came from">
                                {r.source_label}
                              </RefLink>
                            </div>
                          )}
                        </>
                      ),
                    },
                    {
                      title: "Status",
                      dataIndex: "status_label",
                      width: 100,
                      render: (v: string, r) => (
                        <Tag color={r.status === "cancelled" ? "red" : r.status === "scheduled" ? "blue" : "default"}>
                          {v}
                        </Tag>
                      ),
                    },
                    {
                      title: "Actions",
                      width: 120,
                      render: (_, r) => (
                        <Space size={4}>
                          <Button size="small" onClick={() => openEditDate(r)}>
                            Edit
                          </Button>
                          <Button
                            size="small"
                            danger
                            icon={<DeleteOutlined />}
                            loading={busy === `del-date-${r.id}`}
                            onClick={() => handleDeleteDate(r.id)}
                          />
                        </Space>
                      ),
                    },
                  ]}
                />
              </div>
            ),
          },
          {
            key: "accounts",
            label: `Calendar Accounts (${accounts.length})`,
            children: <CalendarAccountsTab accounts={accounts} onChanged={refreshAll} />,
          },
        ]}
      />
    </Modal>
  );
}
