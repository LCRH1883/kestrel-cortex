import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Form, Input, Modal, Select } from "antd";
import { useEffect } from "react";
import { partyGroupLabel } from "@caseorg/ui/parties/selection";
import {
  AUDIENCE_OPTIONS, CLASSIFICATION_OPTIONS, createLetterTemplate, DELIVERY_OPTIONS, updateLetterTemplate, type LetterTemplate,
  type RecipientDirectory,
} from "./api";
import { PLACEHOLDERS } from "./templateWords";

interface Values {
  name: string;
  audience: string;
  scope: "case" | "global";
  target: "general" | "group" | "person";
  groupId?: number;
  partyId?: number;
  classification: string;
  classificationLabel?: string;
  delivery: string;
  subject: string;
  body: string;
  notes: string;
}

const NEW: Values = {
  name: "", audience: "general", scope: "case", target: "general", classification: "none", classificationLabel: "", delivery: "letter",
  subject: "Re: {{case_title}} ({{court_file_number}})", body: "Dear {{recipient_name}},\n\n\nYours faithfully,\n\n{{sender_name}}", notes: "",
};

const fromTemplate = (t: LetterTemplate): Values => ({
  name: t.name, audience: t.audience || "general", scope: t.scope || "case",
  target: t.target_group ? "group" : t.target_party ? "person" : "general",
  groupId: t.target_group?.id, partyId: t.target_party?.id,
  classification: t.default_classification || "none",
  classificationLabel: t.default_classification === "other" ? t.default_classification_label : "",
  delivery: t.default_delivery_method || "letter", subject: t.subject_template, body: t.body_template, notes: t.notes,
});

/** Write or change a letter template. */
export function LetterTemplateForm({ code, template, directory, onClose, onSaved }: {
  code: string;
  /** Open: a new template, or the one to change. */
  template?: LetterTemplate | "new";
  directory?: RecipientDirectory;
  onClose: () => void;
  onSaved: (saved: LetterTemplate) => void;
}) {
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  const [form] = Form.useForm<Values>();
  const target = Form.useWatch("target", form);
  const classification = Form.useWatch("classification", form);
  const editing = template && template !== "new" ? template : undefined;
  const save = useMutation({
    mutationFn: (v: Values) => {
      const payload = {
        name: v.name.trim(), audience: v.audience, scope: v.scope,
        target_group_id: v.target === "group" ? v.groupId ?? null : null,
        target_party_id: v.target === "person" ? v.partyId ?? null : null,
        default_classification: v.classification,
        default_classification_label: (v.classificationLabel ?? "").trim(),
        default_delivery_method: v.delivery,
        subject_template: v.subject.trim(), body_template: v.body, notes: v.notes.trim(),
      };
      return editing ? updateLetterTemplate(code, editing.id, payload) : createLetterTemplate(code, payload);
    },
    onSuccess: (saved) => {
      void qc.invalidateQueries({ queryKey: ["letter-templates", code] });
      message.success(editing ? "Letter template updated" : "Letter template saved");
      onSaved(saved);
      onClose();
    },
  });
  useEffect(() => {
    if (!template) return;
    save.reset();
    form.resetFields();
    form.setFieldsValue(template === "new" ? NEW : fromTemplate(template));
  }, [template]); // eslint-disable-line react-hooks/exhaustive-deps

  const people = [
    ...(directory?.parties ?? []).map((p) => ({ value: p.party_id, label: `${p.name} (${p.role_label})` })),
    ...(directory?.people ?? []).map((p) => ({ value: p.id, label: `${p.name} (${p.role_label})` })),
  ].filter((o, i, all) => all.findIndex((x) => x.value === o.value) === i);

  return (
    <Modal title={editing ? `Edit template: ${editing.name}` : "New letter template"} open={!!template} onCancel={onClose} width={620}
      okText="Save template" confirmLoading={save.isPending} onOk={() => form.submit()} forceRender>
      {save.error && <Alert type="error" showIcon title={save.error.message} />}
      <Form form={form} layout="vertical" requiredMark={false} className="letter-form" initialValues={NEW} onFinish={(v) => save.mutate(v)}>
        <Form.Item name="name" label="Template name" rules={[{ required: true, whitespace: true, message: "Give the template a name" }]}>
          <Input />
        </Form.Item>
        <div className="letter-form-row">
          <Form.Item name="audience" label="Audience"><Select options={[...AUDIENCE_OPTIONS]} /></Form.Item>
          <Form.Item name="scope" label="Use it in">
            <Select options={[{ value: "case", label: "This case only" }, { value: "global", label: "All cases" }]} />
          </Form.Item>
        </div>
        <Form.Item name="target" label="Recipient">
          <Select options={[
            { value: "general", label: "Any recipient" }, { value: "group", label: "A party group" },
            { value: "person", label: "One party, lawyer, witness or third party" },
          ]} />
        </Form.Item>
        {target === "group" && (
          <Form.Item name="groupId" label="Party group">
            <Select placeholder="Choose a party group" options={(directory?.groups ?? []).map((g) => ({ value: g.id, label: partyGroupLabel(g) }))} />
          </Form.Item>
        )}
        {target === "person" && (
          <Form.Item name="partyId" label="Party, lawyer, witness or third party">
            <Select showSearch optionFilterProp="label" placeholder="Choose a person or party" options={people} />
          </Form.Item>
        )}
        <div className="letter-form-row">
          <Form.Item name="classification" label="Classification">
            <Select options={CLASSIFICATION_OPTIONS.map((o) => ({ value: o.value, label: o.label }))} />
          </Form.Item>
          <Form.Item name="delivery" label="Delivery method"><Select options={[...DELIVERY_OPTIONS]} /></Form.Item>
        </div>
        {classification === "other" && <Form.Item name="classificationLabel" label="Classification in your words"><Input /></Form.Item>}
        <Form.Item name="subject" label="Subject line"><Input /></Form.Item>
        <Form.Item name="body" label="Body" extra={<>Filled in for you: {PLACEHOLDERS.map((p) => p.code).join(", ")}</>}>
          <Input.TextArea autoSize={{ minRows: 8, maxRows: 18 }} />
        </Form.Item>
        <Form.Item name="notes" label="When to use it (optional)"><Input /></Form.Item>
      </Form>
    </Modal>
  );
}
