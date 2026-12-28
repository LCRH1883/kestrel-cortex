import { CalendarOutlined } from "@caseorg/ui/icons";
import { useQueryClient } from "@tanstack/react-query";
import { App, Checkbox, Form, Input, Modal, Select } from "antd";
import { useState } from "react";
import type { SendTarget, SendToExtension } from "@caseorg/core-web/features/correspondence/sendTo";
import { COURT_DATE_KIND_OPTIONS, createCourtDate, type CourtDateKind } from "../calendar/api";
import { useCourtTimeChoice } from "../calendar/useCourtTimeChoice";
import "./letters.css";

interface Values {
  kind: CourtDateKind;
  title: string;
  date: string;
  time: string;
  all_day: boolean;
  location: string;
}

/**
 * Send to → Calendar date…: a court date or deadline taken from a letter or an email. It links back to the email or
 * letter it came from (an attachment's date links to its email), and syncs like any other court date.
 */
export function useCalendarSendTo(code: string): SendToExtension {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [form] = Form.useForm<Values>();
  const clock = useCourtTimeChoice();
  const [target, setTarget] = useState<SendTarget>();
  const [saving, setSaving] = useState(false);

  function open(t: SendTarget) {
    clock.clear();
    setTarget(t);
    form.setFieldsValue({ kind: "deadline", title: t.title, date: "", time: "09:30", all_day: false, location: "" });
  }

  async function save() {
    if (!target) return;
    const v = await form.validateFields();
    setSaving(true);
    try {
      await createCourtDate(code, {
        kind: v.kind,
        title: v.title,
        start_at: clock.value("start_at", `${v.date}T${v.all_day ? "00:00" : v.time || "09:30"}`),
        all_day: v.all_day,
        location: v.location ?? "",
        source_label: target.emailLabel ?? target.label,
      });
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["court-dates", code] }),
        qc.invalidateQueries({ queryKey: ["calendar-preview", code] }),
      ]);
      message.success(`Added to the ${code} calendar`);
      setTarget(undefined);
    } catch (e) {
      if (!clock.ask(e)) message.error(e instanceof Error ? e.message : "Couldn't add the date.");
    } finally {
      setSaving(false);
    }
  }

  const allDay = Form.useWatch("all_day", form);
  return {
    items: (t) => [{ key: "send-calendar", label: "Calendar date…", icon: <CalendarOutlined />, onSelect: () => open(t) }],
    node: (
      <Modal
        title={target ? `Calendar date from ${target.emailLabel ?? target.label}` : "Calendar date"}
        open={!!target}
        onCancel={() => setTarget(undefined)}
        onOk={save}
        okText="Add to calendar"
        confirmLoading={saving}
        forceRender
      >
        <Form form={form} layout="vertical" requiredMark={false} onValuesChange={(changed) => {
          if ("date" in changed || "time" in changed || "all_day" in changed) clock.clear();
        }}>
          <Form.Item name="kind" label="Type" rules={[{ required: true }]}>
            <Select options={COURT_DATE_KIND_OPTIONS} />
          </Form.Item>
          <Form.Item name="title" label="Title" rules={[{ required: true, message: "Give the date a title" }]}>
            <Input maxLength={240} />
          </Form.Item>
          <div className="letter-form-row letter-form-row--end">
            <Form.Item name="date" label="Date" rules={[{ required: true, message: "Choose the date" }]}>
              <Input type="date" />
            </Form.Item>
            <Form.Item name="time" label="Time">
              <Input type="time" disabled={allDay} />
            </Form.Item>
            <Form.Item name="all_day" valuePropName="checked">
              <Checkbox>All day</Checkbox>
            </Form.Item>
          </div>
          {clock.question("start_at")}
          <Form.Item name="location" label="Courthouse / courtroom (optional)">
            <Input maxLength={200} />
          </Form.Item>
          <p className="letter-note">
            The date links back to {target?.emailLabel ?? target?.label}. Court dates sync to your calendar when a
            calendar is set up for this case.
          </p>
        </Form>
      </Modal>
    ),
  };
}
