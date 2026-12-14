import { useQuery } from "@tanstack/react-query";
import { Alert, Form, Input, Modal, Radio, Select, Switch, Typography } from "antd";
import { useState } from "react";
import { api, type EvidenceRow } from "@caseorg/api-client/api";
import { draftsApi, type DraftDetail } from "./draftsApi";

interface Values {
  label: string;
  version: number;
  scope: "whole" | "pages";
  pages?: string;
  format: "markdown" | "docx";
  include_headings: boolean;
  title?: string;
}

/** "1-3, 5" -> [1, 2, 3, 5]; null when malformed. */
function parsePages(text: string): number[] | null {
  const out = new Set<number>();
  for (const part of text.split(",").map((p) => p.trim()).filter(Boolean)) {
    const m = part.match(/^(\d+)(?:\s*[-–]\s*(\d+))?$/);
    if (!m) return null;
    const a = Number(m[1]);
    const b = m[2] ? Number(m[2]) : a;
    if (a < 1 || b < a || b - a > 500) return null;
    for (let i = a; i <= b; i++) out.add(i);
  }
  return out.size ? [...out].sort((x, y) => x - y) : null;
}

/** Extract pages or a whole source (only sources visible in this proceeding) into a Markdown note or Word draft. */
export function FromSourceModal({
  code,
  open,
  onClose,
  onCreated,
}: {
  code: string;
  open: boolean;
  onClose: () => void;
  onCreated: (doc: DraftDetail) => void;
}) {
  const [form] = Form.useForm<Values>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const evidence = useQuery({
    queryKey: ["evidence", code, "all"],
    queryFn: () => api<EvidenceRow[]>(`proceedings/${encodeURIComponent(code)}/evidence?area=all`),
    enabled: open,
  });
  const label = Form.useWatch("label", form);
  const scope = Form.useWatch("scope", form);
  const row = evidence.data?.find((r) => r.label === label);

  async function submit(v: Values) {
    setError(null);
    const pages = v.scope === "pages" ? parsePages(v.pages ?? "") : [];
    if (v.scope === "pages" && !pages) {
      setError("Enter pages like 2, 4-5.");
      return;
    }
    setBusy(true);
    try {
      const doc = await draftsApi.fromSource(code, {
        sources: [{ label: v.label, version: v.version, ...(v.scope === "whole" ? { whole: true } : { pages: pages! }) }],
        format: v.format,
        include_headings: v.include_headings,
        title: v.title?.trim() || undefined,
      });
      onClose();
      form.resetFields();
      onCreated(doc);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      title="New note from a source"
      open={open}
      onCancel={onClose}
      onOk={() => form.submit()}
      okText="Create"
      okButtonProps={{ loading: busy }}
      destroyOnHidden
    >
      <Form<Values>
        form={form}
        layout="vertical"
        onFinish={(v) => void submit(v)}
        initialValues={{ scope: "pages", format: "docx", include_headings: true, version: 1 }}
      >
        <Form.Item name="label" label="Source" rules={[{ required: true, message: "Choose a source" }]}>
          <Select
            showSearch
            loading={evidence.isPending}
            placeholder="Evidence label"
            optionFilterProp="label"
            onChange={(l: string) => {
              const r = evidence.data?.find((x) => x.label === l);
              form.setFieldValue("version", r?.version?.number ?? 1);
            }}
            options={(evidence.data ?? []).map((r) => ({ value: r.label, label: `${r.label} · ${r.title}` }))}
          />
        </Form.Item>
        <Form.Item name="version" label="Version" hidden={!row || row.version_count < 2}>
          <Select
            options={Array.from({ length: row?.version_count ?? 1 }, (_, i) => ({ value: i + 1, label: `v${i + 1}` }))}
          />
        </Form.Item>
        <Form.Item name="scope" label="Extract">
          <Radio.Group
            options={[
              { value: "pages", label: "Selected pages" },
              { value: "whole", label: "Whole source" },
            ]}
          />
        </Form.Item>
        {scope === "pages" && (
          <Form.Item name="pages" label="PDF pages" rules={[{ required: true, message: "Enter pages, e.g. 2, 4-5" }]}>
            <Input placeholder="e.g. 2, 4-5" inputMode="numeric" />
          </Form.Item>
        )}
        <Form.Item name="format" label="Format">
          <Radio.Group
            options={[
              { value: "docx", label: "Word document" },
              { value: "markdown", label: "Markdown note" },
            ]}
          />
        </Form.Item>
        <Form.Item name="include_headings" label="Include source labels and page headings" valuePropName="checked">
          <Switch />
        </Form.Item>
        <Form.Item name="title" label="Title (optional)">
          <Input maxLength={300} />
        </Form.Item>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          Source links (label, version, pages and the original quotation) are always kept, whatever you choose here.
          Text from scanned pages is marked as OCR text.
        </Typography.Text>
        {error && <Alert type="error" title={error} style={{ marginTop: 12 }} />}
      </Form>
    </Modal>
  );
}
