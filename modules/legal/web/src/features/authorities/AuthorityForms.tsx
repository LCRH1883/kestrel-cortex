import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Form, Input, InputNumber, Select } from "antd";
import { useRef, useState, type ReactNode } from "react";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { authorityUrl } from "@caseorg/ui/links/urls";
import "@caseorg/core-web/features/chronology/chronology.css";
import { duplicateOf, parseReference, type AuthorityDetail, type ParsedReferenceFields, type ParseReferenceResult } from "./types";

type FieldName = keyof ParsedReferenceFields;

/** Form fields a pasted reference can fill, with the label shown when offering to replace. */
const PARSED_FIELDS: { name: FieldName; label: string }[] = [
  { name: "style_of_cause", label: "Style of cause" },
  { name: "neutral_citation", label: "Neutral citation" },
  { name: "court", label: "Court" },
  { name: "year", label: "Year" },
  { name: "jurisdiction", label: "Jurisdiction" },
  { name: "url", label: "Address" },
  { name: "language", label: "Language" },
  { name: "canlii_db", label: "CanLII database" },
  { name: "canlii_case_id", label: "CanLII case id" },
  { name: "source", label: "Source" },
];

const isBlank = (v: unknown) => v === undefined || v === null || v === "";

/** New authority, or edit one (PATCH) when `authority` is given. Lives in the right panel. */
export function AuthorityForm({ code, authority, onDone, onCancel, onOpenExisting }: {
  code: string;
  authority?: AuthorityDetail;
  onDone: (id: number) => void;
  onCancel?: () => void;
  /** Called when the user follows an "Already saved" link (the link itself navigates). */
  onOpenExisting?: (id: number) => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();
  const editing = !!authority;
  const initialCopy = authority?.copy?.label ?? "";
  const [paste, setPaste] = useState("");
  const [parsed, setParsed] = useState<ParseReferenceResult | null>(null);
  const [conflicts, setConflicts] = useState<{ name: FieldName; label: string; value: string | number }[]>([]);
  const [duplicate, setDuplicate] = useState<{ id: number; detail: string } | null>(null);

  const revision = useRef(0);
  const automatic = useRef(new Map<FieldName, unknown>());

  function clearPreview() {
    revision.current++;
    setDuplicate(null);
    setParsed(null);
    setConflicts([]);
  }

  function changePaste(text: string) {
    clearPreview();
    // Only roll back untouched suggestions. Keep the user's own edits.
    if (automatic.current.size) {
      const previous = [...automatic.current].map(([name, value]) => ({ name, value: value ?? (name === "year" ? null : "") }));
      form.setFields(previous);
    }
    automatic.current.clear();
    setPaste(text);
  }

  function applyReference(result: ParseReferenceResult) {
    const fill: Record<string, unknown> = {};
    for (const { name } of PARSED_FIELDS) {
      const value = result.fields[name];
      const current = form.getFieldValue(name);
      if (isBlank(value) || String(current ?? "").trim() === String(value)) continue;
      if (!automatic.current.has(name)) automatic.current.set(name, current);
      fill[name] = value;
    }
    form.setFieldsValue(fill);
    setConflicts([]);
  }

  const read = useMutation({
    mutationFn: ({ text }: { text: string; revision: number }) => parseReference(code, text),
    onSuccess: (r, request) => {
      if (request.revision !== revision.current) return;
      setParsed(r);
      if (r.kind === "unknown" || r.kind === "canlii_short_link") return;
      const differ: typeof conflicts = [];
      for (const { name, label } of PARSED_FIELDS) {
        const value = r.fields[name];
        const current = form.getFieldValue(name);
        if (!isBlank(value) && !isBlank(current) && String(current).trim() !== String(value))
          differ.push({ name, label, value: value as string | number });
      }
      // Never fill hidden identifiers from a different decision while a conflict is pending.
      if (differ.length) setConflicts(differ);
      else applyReference(r);
    },
    onError: (e: Error, request) => {
      if (request.revision === revision.current) message.error(e.message);
    },
  });

  function readPaste(text: string) {
    if (!text.trim()) return;
    clearPreview();
    read.mutate({ text: text.trim(), revision: revision.current });
  }

  const save = useMutation({
    mutationFn: (values: Record<string, unknown>) => {
      const body: Record<string, unknown> = {
        ...values,
        evidence_label: values.evidence_label || null,
        decision_date: values.decision_date || null,
      };
      for (const k of ["canlii_db", "canlii_case_id", "docket_number", "language"]) body[k] = body[k] ?? "";
      if (!body.source) delete body.source;
      // Editing: only send the copy when it changed (a copy with cited passages cannot be replaced).
      if (editing && (values.evidence_label || "") === initialCopy) delete body.evidence_label;
      return api<AuthorityDetail>(editing ? `proceedings/${code}/authorities/${authority.id}` : `proceedings/${code}/authorities`, {
        method: editing ? "PATCH" : "POST",
        body: JSON.stringify(body),
      });
    },
    onSuccess: (a) => {
      qc.invalidateQueries({ queryKey: ["authorities", code] });
      qc.invalidateQueries({ queryKey: ["authority", code] });
      if (!editing) {
        automatic.current.clear();
        form.resetFields();
        setPaste("");
        setParsed(null);
        setConflicts([]);
      }
      setDuplicate(null);
      message.success(editing ? "Authority saved" : "Authority added");
      onDone(a.id);
    },
    onError: (e: Error) => {
      const id = duplicateOf(e);
      if (id) setDuplicate({ id, detail: e.message });
      else message.error(e.message);
    },
  });

  const existing = parsed?.existing && parsed.existing.id !== authority?.id ? parsed.existing : null;
  const existingLink = (id: number, text: ReactNode) => (
    <RefLink to={authorityUrl(code, id)} title="Open the saved authority" onClick={() => onOpenExisting?.(id)}>
      {text}
    </RefLink>
  );

  return (
    <>
      <div className="au-paste">
        <label className="au-paste-label" htmlFor={`au-paste-${authority?.id ?? "new"}`}>
          Paste a CanLII link or citation
        </label>
        <Input.Search
          id={`au-paste-${authority?.id ?? "new"}`}
          value={paste}
          disabled={save.isPending}
          onChange={(e) => changePaste(e.target.value)}
          placeholder="CanLII link or neutral citation"
          enterButton={<Button type="primary" aria-label="Read" aria-busy={read.isPending} disabled={read.isPending}>Read</Button>}
          maxLength={2000}
          loading={read.isPending}
          onSearch={readPaste}
        />
        {parsed && (
          <div className="au-paste-result" role="status">
            {parsed.message && <div>{parsed.message}</div>}
            {parsed.url_derived && (
              <div className="u5-flag">
                <span className="dot u5-dot-warn" aria-hidden />
                Link built from the citation. Check it opens.
              </div>
            )}
            {existing && (
              <div className="u5-flag">
                <span className="dot u5-dot-ok" aria-hidden />
                Already saved:{" "}
                {existingLink(
                  existing.id,
                  <>
                    <i>{existing.style_of_cause}</i>{" "}
                    <span className="mono">{existing.neutral_citation || existing.reporter_citation || existing.citation}</span>
                  </>,
                )}
              </div>
            )}
            {conflicts.length > 0 && (
              <div>
                <span className="muted">Differs from what you entered: </span>
                {conflicts.map((c, i) => (
                  <span key={c.name}>
                    {i > 0 && "; "}
                    {c.label} <span className="mono">{String(c.value)}</span>
                  </span>
                ))}{" "}
                <Button
                  size="small"
                  type="link"
                  className="au-inline-btn"
                  onClick={() => applyReference(parsed)}
                >
                  Replace
                </Button>
              </div>
            )}
            {parsed.search_url && (
              <div>
                <a href={parsed.search_url} target="_blank" rel="noopener noreferrer">
                  Search on CanLII
                </a>{" "}
                <span className="muted">(opens in your browser)</span>
              </div>
            )}
          </div>
        )}
      </div>
      <Form
        form={form}
        layout="vertical"
        className="u5-form"
        initialValues={
          authority
            ? {
                style_of_cause: authority.style_of_cause,
                neutral_citation: authority.neutral_citation,
                reporter_citation: authority.reporter_citation,
                court: authority.court,
                year: authority.year,
                jurisdiction: authority.jurisdiction,
                url: authority.url,
                evidence_label: initialCopy,
                notes: authority.notes,
                decision_date: authority.decision_date ?? "",
                docket_number: authority.docket_number,
                language: authority.language,
                canlii_db: authority.canlii_db,
                canlii_case_id: authority.canlii_case_id,
                source: authority.source,
              }
            : { language: "" }
        }
        onValuesChange={(changed) => {
          for (const key of Object.keys(changed)) automatic.current.delete(key as FieldName);
          if ("neutral_citation" in changed || "url" in changed) {
            changePaste("");
            // A manually changed identity must not keep a saved case's invisible identifiers.
            form.setFieldsValue({ canlii_db: "", canlii_case_id: "" });
          } else if (conflicts.length || read.isPending) clearPreview();
        }}
        onFinish={(v) => { if (!read.isPending) save.mutate(v); }}
      >
        <Form.Item name="canlii_db" hidden>
          <Input />
        </Form.Item>
        <Form.Item name="canlii_case_id" hidden>
          <Input />
        </Form.Item>
        <Form.Item name="source" hidden>
          <Input />
        </Form.Item>
        <Form.Item name="style_of_cause" label="Style of cause" rules={[{ required: true, message: "Required" }]}>
          <Input placeholder="Case name" />
        </Form.Item>
        <div className="au-form-row">
          <Form.Item name="neutral_citation" label="Neutral citation" className="au-grow">
            <Input placeholder="Neutral citation" />
          </Form.Item>
          <Form.Item name="reporter_citation" label="Reporter citation" className="au-grow">
            <Input placeholder="Reported citation" />
          </Form.Item>
        </div>
        <div className="au-form-row">
          <Form.Item name="court" label="Court" className="au-grow">
            <Input />
          </Form.Item>
          <Form.Item name="docket_number" label="Docket number" className="au-w-date">
            <Input />
          </Form.Item>
        </div>
        <div className="au-form-row">
          <Form.Item name="year" label="Year">
            <InputNumber min={1600} max={2200} className="au-w-year" />
          </Form.Item>
          <Form.Item name="decision_date" label="Decision date">
            <Input type="date" className="au-w-date" />
          </Form.Item>
        </div>
        <div className="au-form-row">
          <Form.Item name="jurisdiction" label="Jurisdiction" className="au-grow">
            <Input />
          </Form.Item>
          <Form.Item name="language" label="Language">
            <Select
              className="au-w-lang"
              options={[
                { value: "", label: "—" },
                { value: "en", label: "English" },
                { value: "fr", label: "French" },
              ]}
            />
          </Form.Item>
        </div>
        <Form.Item name="url" label="Official or CanLII address (kept as text, never fetched)">
          <Input />
        </Form.Item>
        <Form.Item
          name="evidence_label"
          label="Imported copy (evidence label, optional)"
          extra={`Must be a source permitted in ${code}. It stays subject to that source's permissions.`}
        >
          <Input placeholder="Evidence label" className="au-w-date" />
        </Form.Item>
        <Form.Item
          name="notes"
          label="General notes, shared across all cases"
          extra="Notes for one case go in “Why it matters” on the authority's details."
        >
          <Input.TextArea rows={2} />
        </Form.Item>
        {duplicate && (
          <div className="au-paste-result" role="alert">
            <div className="u5-flag">
              <span className="dot u5-dot-warn" aria-hidden />
              {duplicate.detail || "This authority is already saved."}
            </div>
            {existingLink(duplicate.id, "Open the saved authority")}
          </div>
        )}
        <div className="u5-form-actions">
          <Button type="primary" htmlType="submit" disabled={read.isPending} loading={save.isPending}>
            {editing ? "Save" : "Add authority"}
          </Button>
          {onCancel && <Button onClick={onCancel}>Cancel</Button>}
        </div>
      </Form>
    </>
  );
}
