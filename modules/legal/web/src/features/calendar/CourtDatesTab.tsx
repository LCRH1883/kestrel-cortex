import { DeleteOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Checkbox, Form, Input, InputNumber, Select, Table } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, documentsUrl } from "@caseorg/ui/links/urls";
import { StatusChip } from "@caseorg/ui/shell/parts";
import {
  COURT_DATE_KIND_OPTIONS,
  COURT_DATE_STATUS_OPTIONS,
  createCourtDate,
  deleteCourtDate,
  updateCourtDate,
  type CourtDateItem,
} from "./api";
import { sourceWords } from "../register/replyDates";
import { courtTimeInput, courtTimeText } from "./courtTime";
import { useCourtTimeChoice } from "./useCourtTimeChoice";
import { OrderDates } from "./OrderDates";
import type { Working } from "./useWorking";

const STATUS_TONE: Record<string, "info" | "bad"> = { scheduled: "info", cancelled: "bad" };

/** The case's court and trial dates: add, change and delete them. */
export function CourtDatesTab({ code, dates, focusId, work, onChanged, onLeave }: {
  code: string;
  /** Undefined until read. */
  dates: CourtDateItem[] | undefined;
  /** A court date to point out at the top. */
  focusId: number | null;
  work: Working;
  onChanged: () => Promise<void>;
  /** A link to another place was followed: close the window. */
  onLeave: () => void;
}) {
  const [form] = Form.useForm();
  const clock = useCourtTimeChoice();
  const [editing, setEditing] = useState<CourtDateItem | null>(null);
  const [showForm, setShowForm] = useState(false);

  function openNew() {
    clock.clear();
    work.clearError();
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({ kind: "trial", status: "scheduled", all_day: false, reminder_minutes: 60 });
    setShowForm(true);
  }

  function openEdit(cd: CourtDateItem) {
    clock.clear();
    work.clearError();
    setEditing(cd);
    form.setFieldsValue({
      kind: cd.kind,
      title: cd.title,
      status: cd.status,
      // In the date's own zone: the server reads the edited time back in it.
      start_at: courtTimeInput(cd.start_at, cd.timezone),
      end_at: courtTimeInput(cd.end_at, cd.timezone),
      all_day: cd.all_day,
      location: cd.location,
      judicial_officer: cd.judicial_officer,
      reminder_minutes: cd.reminder_minutes,
      court_notes: cd.court_notes,
    });
    setShowForm(true);
  }

  const save = (values: Record<string, unknown>) =>
    work.run("save-date", async () => {
      const payload = {
        ...values,
        start_at: clock.value("start_at", String(values.start_at ?? ""), editing ? courtTimeInput(editing.start_at, editing.timezone) : undefined),
        end_at: clock.value("end_at", String(values.end_at ?? ""), editing ? courtTimeInput(editing.end_at, editing.timezone) : undefined),
      };
      try {
        if (editing) await updateCourtDate(code, editing.id, payload);
        else await createCourtDate(code, payload);
      } catch (err) {
        if (clock.ask(err)) return;
        throw err;
      }
      setShowForm(false);
      setEditing(null);
      await onChanged();
    });
  const remove = (id: number) =>
    work.run(`del-date-${id}`, async () => {
      await deleteCourtDate(code, id);
      await onChanged();
    });

  const opened = focusId != null ? dates?.find((d) => d.id === focusId) : undefined;
  return (
    <div className="cal-tab">
      <div className="cal-row">
        <p className="cal-quiet">Trial dates, pre-trial and case planning conferences, and court deadlines.</p>
        <Button type={showForm ? "default" : "primary"} icon={showForm ? undefined : <PlusOutlined aria-hidden />}
          onClick={() => (showForm ? setShowForm(false) : openNew())}>
          {showForm ? "Cancel" : "Add court / trial date"}
        </Button>
      </div>

      {focusId != null && dates && !opened && <Alert type="info" showIcon title="The court date you opened has since been removed." />}
      {opened && (
        <div className="cal-opened" role="group" aria-label="The court date you opened">
          <div>
            <div className="cal-quiet">The court date you opened</div>
            <div>
              <span className="num">{courtTimeText(opened.start_at, opened.timezone, opened.all_day)}</span>
              {opened.start_occurrence && ` · ${opened.start_occurrence}`}
              {" · "}{opened.kind_label} · {opened.title} · {opened.status_label}
            </div>
          </div>
          <Button onClick={() => openEdit(opened)}>Edit</Button>
        </div>
      )}

      {showForm && (
        <Form form={form} layout="vertical" onFinish={save} className="cal-form" aria-label={editing ? "Edit court date" : "Add a court date"}>
            <div className="cal-grid">
              <Form.Item name="kind" label="Type" rules={[{ required: true }]}>
                <Select options={COURT_DATE_KIND_OPTIONS} />
              </Form.Item>
              <Form.Item name="title" label="Title" rules={[{ required: true }]}>
                <Input placeholder="Hearing type and duration" />
              </Form.Item>
              <Form.Item name="status" label="Status" rules={[{ required: true }]}>
                <Select options={COURT_DATE_STATUS_OPTIONS} />
              </Form.Item>
              <Form.Item name="start_at" label="Start date & time" rules={[{ required: true }]}
                extra={clock.question("start_at") ?? (editing?.start_occurrence && `Saved · ${editing.start_occurrence}`)}>
                <Input type="datetime-local" onChange={() => clock.clear("start_at")} />
              </Form.Item>
              <Form.Item name="end_at" label="End date & time (optional)"
                extra={clock.question("end_at") ?? (editing?.end_occurrence && `Saved · ${editing.end_occurrence}`)}>
                <Input type="datetime-local" onChange={() => clock.clear("end_at")} />
              </Form.Item>
              <Form.Item name="reminder_minutes" label="Reminder (minutes before)">
                <InputNumber min={0} max={40320} className="cal-wide" />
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
            <Button type="primary" htmlType="submit" loading={work.busy === "save-date"}>
              {editing ? "Save changes" : "Add date"}
            </Button>
        </Form>
      )}

      <Table<CourtDateItem>
        rowKey="id"
        loading={!dates}
        pagination={{ pageSize: 8, hideOnSinglePage: true }}
        rowClassName={(r) => (r.id === focusId ? "is-selected" : "")}
        dataSource={dates ?? []}
        locale={{ emptyText: "No court or trial dates recorded for this case yet." }}
        columns={[
          {
            title: "Start",
            dataIndex: "start_at",
            width: 170,
            render: (v: string, r) => <>
              <span className="num">{courtTimeText(v, r.timezone, r.all_day)}</span>
              {r.start_occurrence && <div className="cal-quiet">{r.start_occurrence}</div>}
            </>,
          },
          { title: "Type", dataIndex: "kind_label", width: 170 },
          {
            title: "Title",
            dataIndex: "title",
            render: (v: string, r) => (
              <>
                {v}
                {r.reply_to && (
                  <div className="cal-quiet">Reply to <RefLink to={documentsUrl(code, r.reply_to.id)}>{r.reply_to.label}</RefLink></div>
                )}
                {(r.source_label || r.basis) && (
                  <div className="cal-quiet">
                    {sourceWords(r).text}{" "}
                    {r.source_label && (
                      <RefLink to={correspondenceUrl(code, r.source_label)} title="Open where this date came from">{r.source_label}</RefLink>
                    )}
                    {r.basis_note && ` · ${r.basis_note}`}
                  </div>
                )}
              </>
            ),
          },
          {
            title: "Status",
            dataIndex: "status_label",
            width: 130,
            render: (v: string, r) => <StatusChip tone={STATUS_TONE[r.status]}>{v}</StatusChip>,
          },
          {
            title: <span className="sr-only">Actions</span>,
            width: 120,
            render: (_, r) => (
              <div className="cal-buttons">
                <Button size="small" onClick={() => openEdit(r)}>Edit</Button>
                <Button size="small" type="text" danger icon={<DeleteOutlined />} aria-label={`Delete ${r.title}`} title="Delete"
                  loading={work.busy === `del-date-${r.id}`} onClick={() => remove(r.id)} />
              </div>
            ),
          },
        ]}
      />
      <OrderDates code={code} onLeave={onLeave} />
    </div>
  );
}
