import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Checkbox, Form, Input, Select } from "antd";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, api, type Proceeding } from "@caseorg/api-client/api";
import { proceedingName } from "@caseorg/ui/cases/proceedingName";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { DeleteCaseModal } from "../CaseTrash";
import { CaseStageField } from "../board/CaseStageField";
import { changedFields, courtValues, type CourtValues } from "./courtValues";

const STATUS_OPTIONS = [
  { value: "active", label: "Active" },
  { value: "stayed", label: "Stayed" },
  { value: "closed", label: "Closed" },
];

/** Court and title: every field optional except the label and the short code; saved together from the header. */
export function CourtDetails({ proceeding: p }: { proceeding: Proceeding }) {
  const [form] = Form.useForm<CourtValues>();
  const { message } = AntApp.useApp();
  const [error, setError] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const now = Form.useWatch([], form) as CourtValues | undefined;
  const [deleting, setDeleting] = useState(false);

  // Refill only when a saved field changes: choosing a stage must not drop what is typed.
  const saved = JSON.stringify(courtValues(p));
  useEffect(() => form.setFieldsValue(JSON.parse(saved) as CourtValues), [saved, form]);
  const changes = now ? changedFields(courtValues(p), now) : 0;

  const save = useMutation({
    mutationFn: (v: CourtValues) =>
      api<Proceeding>(`proceedings/${encodeURIComponent(p.code)}`, {
        method: "PATCH",
        body: JSON.stringify({
          label: v.label.trim(),
          title_is_custom: !v.title_from_parties,
          ...(v.title_from_parties ? {} : { title: (v.title ?? "").trim() }),
          court: (v.court ?? "").trim(),
          registry: (v.registry ?? "").trim(),
          court_file_number: (v.court_file_number ?? "").trim(),
          status: v.status,
          ...(v.code.trim() !== p.code ? { code: v.code.trim() } : {}),
        }),
      }),
    onSuccess: async (done) => {
      setError(null);
      queryClient.setQueryData(["proceeding", done.code], done);
      await queryClient.invalidateQueries({ queryKey: ["proceedings"] });
      message.success("Saved");
      if (done.code !== p.code) navigate(`/c/${done.code}/case/details`, { replace: true });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not save."),
  });

  const undo = () => {
    form.resetFields();
    form.setFieldsValue(courtValues(p));
    setError(null);
  };

  return (
    <div className="it-scroll">
      <PageHeader title="Details" sub="Only the case label and short code are needed. Add the rest when you know it."
        actions={<>
          {changes > 0 && <>
            <span className="muted" role="status">{changes} {changes === 1 ? "change" : "changes"} not saved</span>
            <Button type="text" onClick={undo}>{changes === 1 ? "Undo change" : "Undo changes"}</Button>
          </>}
          <Button type="primary" htmlType="submit" form="court-details" loading={save.isPending}>Save</Button>
        </>} />
      <Form<CourtValues> form={form} name="court-details" layout="vertical" requiredMark={false} className="court-form" onFinish={(v) => save.mutate(v)}>
        {error && <Alert type="error" showIcon title={error} />}
        <Part title="Name" text="How the case shows in the app and on court documents.">
          <Form.Item name="label" label="Case label" extra="The short name you see in the app."
            rules={[{ required: true, whitespace: true, message: "Give the case a name" }, { max: 200, message: "Max 200 characters" }]}>
            <Input />
          </Form.Item>
          <Form.Item name="title" label="Title (style of cause)" className="court-tight" rules={[{ max: 300, message: "Max 300 characters" }]}>
            <Input placeholder="Case title as filed" disabled={now?.title_from_parties} />
          </Form.Item>
          <Form.Item name="title_from_parties" valuePropName="checked">
            <Checkbox>Build the title from the parties</Checkbox>
          </Form.Item>
        </Part>
        <Part title="Court" text="Where the case is filed.">
          <div className="court-pair">
            <Form.Item name="court" label="Court" rules={[{ max: 120, message: "Max 120 characters" }]}>
              <Input placeholder="Full court name" />
            </Form.Item>
            <Form.Item name="registry" label="Registry" rules={[{ max: 60, message: "Max 60 characters" }]}>
              <Input placeholder="Registry location" />
            </Form.Item>
            <Form.Item name="court_file_number" label="Court file number" extra="The registry gives this when the first pleading is filed."
              rules={[{ max: 60, message: "Max 60 characters" }]}>
              <Input className="mono" placeholder="Court file number" />
            </Form.Item>
            <Form.Item name="status" label="Status">
              <Select options={STATUS_OPTIONS} />
            </Form.Item>
          </div>
        </Part>
        <Part title="In the app" text="Used on the All cases board and in links.">
          <Form.Item label="Stage" extra="Saved as soon as you choose.">
            <CaseStageField proceeding={p} />
          </Form.Item>
          <Form.Item name="code" label="Short code" extra="Used in links. Old links keep working after a change."
            rules={[
              { required: true, message: "Enter a code" },
              { max: 20, message: "Max 20 characters" },
              { pattern: /^[A-Za-z0-9_-]+$/, message: "Letters, digits, - or _ only" },
            ]}>
            <Input className="mono court-code" />
          </Form.Item>
        </Part>
        <div className="court-delete">
          <div>
            <h2>Delete this case</h2>
            <p>Moves it to Deleted cases, where you can restore it. Evidence shared with another case stays there.</p>
          </div>
          <Button danger onClick={() => setDeleting(true)}>Delete case…</Button>
        </div>
      </Form>
      <DeleteCaseModal
        code={p.code}
        label={proceedingName(p)}
        open={deleting}
        onClose={() => setDeleting(false)}
        onDeleted={() => navigate("/", { replace: true })}
      />
    </div>
  );
}

function Part({ title, text, children }: { title: string; text: string; children: React.ReactNode }) {
  return (
    <section className="court-part" aria-label={title}>
      <div><h2>{title}</h2><p>{text}</p></div>
      <div>{children}</div>
    </section>
  );
}
