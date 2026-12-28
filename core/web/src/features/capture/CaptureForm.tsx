import { CheckCircleOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Checkbox, Form, Input, InputNumber, Radio, Select, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { authorityUrl } from "@caseorg/ui/links/urls";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { capture, capturePreview, type CaptureIn, type CapturePreview } from "./api";
import type { CapturedPage } from "./bookmarklet";
import type { SavedCapture } from "./CaptureDone";

const FORM_ID = "capture-form";

type Mode = "existing" | "new";
type PinpointRole = NonNullable<CaptureIn["attach"]>["role"];

/** What the form needs from the product's case law screens; CapturePage passes it in. */
export interface CaptureLaw {
  roles: { value: PinpointRole; label: string }[];
  /** The id of the authority a save was refused for, when it is already saved. */
  duplicateOf: (e: unknown) => number | null | undefined;
}

interface ArgumentChoice {
  id: number;
  side_label: string;
  title: string;
}

interface FormValues {
  mode: Mode;
  authority: Record<string, unknown>;
  withPinpoint: boolean;
  pinpoint: { kind: "para" | "page"; start?: string; end?: string; proposition?: string; quote?: string };
  case_note?: string;
  claim?: string;
  argument_id?: number;
  role: PinpointRole;
}

/** Three steps: which decision, which paragraph, what it supports. The Save button is in the page header. */
export function CaptureForm({ code, page, law, onSaved, onCancel }: {
  code: string;
  law: CaptureLaw;
  page: CapturedPage;
  onSaved: (s: SavedCapture) => void;
  onCancel: () => void;
}) {
  const [saving, setSaving] = useState(false);
  const preview = useQuery({
    queryKey: ["capture-preview", code, page.url, page.title, page.selection],
    queryFn: () => capturePreview(code, page),
    staleTime: Infinity,
    retry: false,
  });
  return (
    <>
      <PageHeader
        title="Send to Cortex Case"
        sub="One passage from your browser. Nothing is saved until you press Save."
        actions={<>
          <Button onClick={onCancel}>Cancel</Button>
          <Button type="primary" htmlType="submit" form={FORM_ID} loading={saving} disabled={!preview.isSuccess}>Save to {code}</Button>
        </>}
      />
      <div className="cap-scroll">
        {preview.isPending ? (
          <div className="cap-body">
            <Skeleton active />
          </div>
        ) : preview.isError ? (
          <div className="cap-body">
            <Alert type="error" title="Could not read the captured page" description={preview.error.message} />
          </div>
        ) : (
          <CaptureFields code={code} law={law} preview={preview.data} onSaved={onSaved} onSaving={setSaving} />
        )}
      </div>
    </>
  );
}

function CaptureFields({ code, law, preview, onSaved, onSaving }: {
  code: string;
  law: CaptureLaw;
  preview: CapturePreview;
  onSaved: (s: SavedCapture) => void;
  /** The Save button is in the page header, outside the form. */
  onSaving: (saving: boolean) => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [form] = Form.useForm<FormValues>();
  const [existing, setExisting] = useState(preview.existing);
  const [duplicate, setDuplicate] = useState<{ id: number; detail: string } | null>(null);
  const mode = Form.useWatch("mode", form) ?? (existing ? "existing" : "new");
  const withPinpoint = Form.useWatch("withPinpoint", form) ?? true;
  const claim = Form.useWatch("claim", form);

  const claims = useQuery({ queryKey: ["claims", code], queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`) });
  const args = useQuery({
    queryKey: ["arguments", code, claim],
    queryFn: () => api<ArgumentChoice[]>(`proceedings/${code}/arguments?claim=${encodeURIComponent(claim!)}`),
    enabled: !!claim,
  });

  const f = preview.reference.fields;
  const initialValues: FormValues = {
    mode: existing ? "existing" : "new",
    authority: {
      style_of_cause: preview.style_of_cause || f.style_of_cause,
      neutral_citation: f.neutral_citation,
      reporter_citation: "",
      court: f.court,
      year: f.year,
      jurisdiction: f.jurisdiction,
      url: f.url || preview.source_url,
      language: f.language,
      canlii_db: f.canlii_db,
      canlii_case_id: f.canlii_case_id,
      source: f.source,
      docket_number: "",
      decision_date: "",
    },
    withPinpoint: true,
    pinpoint: {
      kind: "para",
      start: preview.paragraph?.start ?? "",
      end: preview.paragraph?.end && preview.paragraph.end !== preview.paragraph.start ? preview.paragraph.end : "",
      proposition: "",
      quote: preview.quote,
    },
    role: "supporting",
  };

  const save = useMutation({
    mutationFn: (v: FormValues) => {
      const body: CaptureIn = {};
      if (v.mode === "existing" && existing) body.authority_id = existing.id;
      else {
        const a: Record<string, unknown> = { ...v.authority, decision_date: v.authority.decision_date || null };
        for (const k of ["neutral_citation", "reporter_citation", "court", "jurisdiction", "url", "language", "canlii_db", "canlii_case_id", "docket_number"])
          a[k] = a[k] ?? "";
        if (!a.source) delete a.source;
        body.authority = a;
      }
      if (v.withPinpoint) {
        body.pinpoint = {
          kind: v.pinpoint.kind,
          start: (v.pinpoint.start ?? "").trim(),
          end: (v.pinpoint.end ?? "").trim(),
          proposition: (v.pinpoint.proposition ?? "").trim(),
          quote: (v.pinpoint.quote ?? "").trim(),
        };
        if (v.claim || v.argument_id) body.attach = { ...(v.argument_id ? { argument_id: v.argument_id } : { claim: v.claim }), role: v.role };
      }
      const note = (v.case_note ?? "").trim();
      if (note) body.case_note = note;
      return capture(code, body);
    },
    onSuccess: (r, v) => {
      qc.invalidateQueries({ queryKey: ["authorities", code] });
      qc.invalidateQueries({ queryKey: ["authority", code] });
      qc.invalidateQueries({ queryKey: ["arguments", code] });
      qc.invalidateQueries({ queryKey: ["brief", code] });
      const a = r.authority;
      const pin = a.pinpoints.find((p) => p.id === r.pinpoint_id);
      const use = pin?.uses.find((u) => u.id === r.use_id);
      message.success("Saved");
      onSaved({
        code,
        authorityId: a.id,
        styleOfCause: a.style_of_cause,
        citation: a.neutral_citation || a.reporter_citation || a.citation,
        pinpointLabel: pin?.label ?? null,
        attachedTo: r.use_id
          ? {
              claim: use?.claim ?? v.claim ?? null,
              argument: use?.argument ? { id: use.argument.id, title: use.argument.title } : null,
            }
          : null,
        noteSaved: !!(v.case_note ?? "").trim(),
      });
    },
    onError: (e: Error) => {
      const id = law.duplicateOf(e);
      if (id) setDuplicate({ id, detail: e.message });
      else message.error(e.message);
    },
  });

  useEffect(() => onSaving(save.isPending), [save.isPending, onSaving]);

  const citation = (a: { neutral_citation: string; reporter_citation: string; citation: string }) =>
    a.neutral_citation || a.reporter_citation || a.citation;

  return (
    <Form<FormValues>
      id={FORM_ID}
      form={form}
      layout="vertical"
      className="u5-form cap-form"
      initialValues={initialValues}
      onFinish={(v) => save.mutate(v)}
    >
      <section className="cap-step" aria-labelledby="cap-step-1">
        <h2 id="cap-step-1">1. The decision</h2>
        {preview.reference.message && mode === "new" && <p className="cap-fine">{preview.reference.message}</p>}
        {existing && (
          <>
            <div className="cap-saved" role="status">
              <CheckCircleOutlined aria-hidden />
              <span>
                Already saved:{" "}
                <RefLink to={authorityUrl(code, existing.id)} title="Open the saved authority">
                  <i>{existing.style_of_cause}</i> <span className="mono">{citation(existing)}</span>
                </RefLink>
              </span>
            </div>
            <Form.Item name="mode">
              <Radio.Group
                aria-label="Save to"
                options={[
                  { value: "existing", label: "Add the passage to it" },
                  { value: "new", label: "It is a different decision" },
                ]}
              />
            </Form.Item>
          </>
        )}
        {mode === "new" && <AuthorityFields urlDerived={preview.reference.url_derived} />}
        {duplicate && (
          <Alert
            type="warning"
            showIcon
            title={duplicate.detail || "This authority is already saved."}
            description={<RefLink to={authorityUrl(code, duplicate.id)} title="Open the saved authority">Open the saved authority</RefLink>}
            action={
              <Button
                size="small"
                onClick={() => {
                  api<CapturePreview["existing"]>(`proceedings/${code}/authorities/${duplicate.id}`)
                    .then((a) => {
                      setExisting(a);
                      form.setFieldValue("mode", "existing");
                      setDuplicate(null);
                    })
                    .catch((e: Error) => message.error(e.message));
                }}
              >
                Add to it instead
              </Button>
            }
          />
        )}
      </section>

      <section className="cap-step" aria-labelledby="cap-step-2">
        <h2 id="cap-step-2">2. The paragraph</h2>
        <Form.Item name="withPinpoint" valuePropName="checked">
          <Checkbox>Save a pinpoint for this passage</Checkbox>
        </Form.Item>
        {withPinpoint && (
          <>
            <div className="cap-row">
              <Form.Item name={["pinpoint", "kind"]} label="By">
                <Radio.Group aria-label="Pinpoint by" options={[{ value: "para", label: "Paragraph" }, { value: "page", label: "Page" }]} />
              </Form.Item>
              <Form.Item name={["pinpoint", "start"]} label="From" className="cap-w-s" rules={[{ required: true, message: "Required" }]}>
                <Input />
              </Form.Item>
              <Form.Item name={["pinpoint", "end"]} label="To (optional)" className="cap-w-s">
                <Input />
              </Form.Item>
            </div>
            {!preview.paragraph && <p className="cap-fine">No paragraph number found at the start of the highlighted text.</p>}
            <Form.Item
              name={["pinpoint", "proposition"]}
              label="What does it stand for, in your words?"
              rules={[{ required: true, whitespace: true, message: "Say what the passage stands for before saving" }]}
            >
              <Input.TextArea autoFocus autoSize={{ minRows: 2, maxRows: 8 }} />
            </Form.Item>
            <Form.Item
              name={["pinpoint", "quote"]}
              label="Quotation (optional)"
              extra={preview.quote_truncated ? "Shortened to 1000 characters; the full text is on the right." : undefined}
            >
              <Input.TextArea className="cap-quote" autoSize={{ minRows: 2, maxRows: 10 }} maxLength={1000} />
            </Form.Item>
          </>
        )}
      </section>

      <section className="cap-step" aria-labelledby="cap-step-3">
        <h2 id="cap-step-3">3. What it supports</h2>
        {withPinpoint && (
          <>
            <Form.Item name="claim" label="Allegation (optional)">
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="Choose later"
                loading={claims.isPending}
                onChange={() => form.setFieldValue("argument_id", undefined)}
                options={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
              />
            </Form.Item>
            <div className="cap-row">
              <Form.Item name="argument_id" label="Argument (optional)" className="cap-grow" tooltip="Without one, the passage is cited on the allegation itself.">
                <Select
                  allowClear
                  disabled={!claim}
                  placeholder="None"
                  loading={!!claim && args.isPending}
                  options={(args.data ?? []).map((x) => ({ value: x.id, label: `${x.side_label}: ${x.title}` }))}
                />
              </Form.Item>
              <Form.Item name="role" label="Role" className="cap-w-m">
                <Select options={law.roles} disabled={!claim} />
              </Form.Item>
            </div>
          </>
        )}
        <Form.Item name="case_note" label="Note (optional)">
          <Input.TextArea aria-label={`Note for ${code}`} placeholder={`Only ${code} will see this`} autoSize={{ minRows: 1, maxRows: 10 }} maxLength={20000} />
        </Form.Item>
      </section>
    </Form>
  );
}

/** Fields for a new authority (the same as Case law, New authority), prefilled from the captured page. */
function AuthorityFields({ urlDerived }: { urlDerived: boolean }) {
  const n = (k: string) => ["authority", k];
  return (
    <>
      <Form.Item name={n("canlii_db")} hidden>
        <Input />
      </Form.Item>
      <Form.Item name={n("canlii_case_id")} hidden>
        <Input />
      </Form.Item>
      <Form.Item name={n("source")} hidden>
        <Input />
      </Form.Item>
      <Form.Item name={n("style_of_cause")} label="Style of cause" rules={[{ required: true, whitespace: true, message: "Required" }]}>
        <Input placeholder="Case name" />
      </Form.Item>
      <div className="cap-row">
        <Form.Item name={n("neutral_citation")} label="Neutral citation" className="cap-grow">
          <Input placeholder="Neutral citation" />
        </Form.Item>
        <Form.Item name={n("reporter_citation")} label="Reporter citation" className="cap-grow">
          <Input placeholder="Reported citation" />
        </Form.Item>
      </div>
      <div className="cap-row">
        <Form.Item name={n("court")} label="Court" className="cap-grow">
          <Input />
        </Form.Item>
        <Form.Item name={n("year")} label="Year" className="cap-w-s">
          <InputNumber min={1600} max={2200} />
        </Form.Item>
        <Form.Item name={n("decision_date")} label="Decision date" className="cap-w-m">
          <Input type="date" />
        </Form.Item>
      </div>
      <div className="cap-row">
        <Form.Item name={n("jurisdiction")} label="Jurisdiction" className="cap-grow">
          <Input />
        </Form.Item>
        <Form.Item name={n("docket_number")} label="Docket number" className="cap-w-m">
          <Input />
        </Form.Item>
        <Form.Item name={n("language")} label="Language" className="cap-w-s">
          <Select
            options={[
              { value: "", label: "Not set" },
              { value: "en", label: "English" },
              { value: "fr", label: "French" },
            ]}
          />
        </Form.Item>
      </div>
      <Form.Item
        name={n("url")}
        label="Address (kept as text, never fetched)"
        extra={urlDerived ? "Built from the citation. Check that it opens." : undefined}
      >
        <Input />
      </Form.Item>
    </>
  );
}
