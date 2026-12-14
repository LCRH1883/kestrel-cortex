import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Form, Input, InputNumber, Segmented, Select } from "antd";
import { useState, type ReactNode } from "react";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { authorityUrl } from "@caseorg/ui/links/urls";
import type { ArgumentRow } from "../claims/legalApi";
import "@caseorg/core-web/features/chronology/chronology.css";
import {
  attachPinpoint,
  duplicateOf,
  parseReference,
  PINPOINT_ROLES,
  type AuthorityDetail,
  type ParsedReferenceFields,
  type ParseReferenceResult,
  type PinpointRole,
} from "./types";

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

  const read = useMutation({
    mutationFn: (text: string) => parseReference(code, text),
    onSuccess: (r) => {
      setParsed(r);
      const fill: Record<string, unknown> = {};
      const differ: typeof conflicts = [];
      for (const { name, label } of PARSED_FIELDS) {
        const value = r.fields[name];
        if (isBlank(value)) continue;
        const current = form.getFieldValue(name);
        if (isBlank(current)) fill[name] = value;
        else if (String(current).trim() !== String(value)) differ.push({ name, label, value: value as string | number });
      }
      form.setFieldsValue(fill);
      setConflicts(differ);
    },
    onError: (e: Error) => message.error(e.message),
  });

  function readPaste(text: string) {
    const t = text.trim();
    if (!t) return;
    setParsed(null);
    setConflicts([]);
    read.mutate(t);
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
          size="small"
          value={paste}
          onChange={(e) => setPaste(e.target.value)}
          placeholder="CanLII link or neutral citation"
          enterButton="Read"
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
                Link built from the citation — check it opens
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
                  onClick={() => {
                    form.setFieldsValue(Object.fromEntries(conflicts.map((c) => [c.name, c.value])));
                    setConflicts([]);
                  }}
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
        onFinish={(v) => save.mutate(v)}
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
        <div style={{ display: "flex", gap: 8 }}>
          <Form.Item name="neutral_citation" label="Neutral citation" style={{ flex: 1 }}>
            <Input placeholder="Neutral citation" />
          </Form.Item>
          <Form.Item name="reporter_citation" label="Reporter citation" style={{ flex: 1 }}>
            <Input placeholder="Reported citation" />
          </Form.Item>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <Form.Item name="court" label="Court" style={{ flex: 1 }}>
            <Input />
          </Form.Item>
          <Form.Item name="docket_number" label="Docket number" style={{ width: 140 }}>
            <Input />
          </Form.Item>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <Form.Item name="year" label="Year">
            <InputNumber min={1600} max={2200} style={{ width: 80 }} />
          </Form.Item>
          <Form.Item name="decision_date" label="Decision date">
            <Input type="date" style={{ width: 140 }} />
          </Form.Item>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <Form.Item name="jurisdiction" label="Jurisdiction" style={{ flex: 1 }}>
            <Input />
          </Form.Item>
          <Form.Item name="language" label="Language">
            <Select
              style={{ width: 96 }}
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
          <Input placeholder="Evidence label" style={{ width: 140 }} />
        </Form.Item>
        <Form.Item
          name="notes"
          label="General notes — shared across all cases"
          extra="Notes for one case go in “Notes for this case” on the authority's details."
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
          <Button type="primary" htmlType="submit" loading={save.isPending}>
            {editing ? "Save" : "Add authority"}
          </Button>
          {onCancel && <Button onClick={onCancel}>Cancel</Button>}
        </div>
      </Form>
    </>
  );
}

export function NewPinpointForm({ code, authorityId, onDone }: { code: string; authorityId: number; onDone?: () => void }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();
  const save = useMutation({
    mutationFn: (values: Record<string, unknown>) =>
      api(`proceedings/${code}/authorities/${authorityId}/pinpoints`, {
        method: "POST",
        body: JSON.stringify({ ...values, verified_on: values.verified_on || null }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["authority", code, authorityId] });
      qc.invalidateQueries({ queryKey: ["authorities", code] });
      form.resetFields();
      message.success("Pinpoint added");
      onDone?.();
    },
    onError: (e: Error) => message.error(e.message),
  });
  return (
    <Form form={form} layout="vertical" className="u5-form" initialValues={{ kind: "para" }} onFinish={(v) => save.mutate(v)}>
      <Form.Item name="kind" label="By">
        <Segmented aria-label="Pinpoint by" options={[{ value: "para", label: "Paragraph" }, { value: "page", label: "Page" }]} />
      </Form.Item>
      <div style={{ display: "flex", gap: 8 }}>
        <Form.Item name="start" label="From" rules={[{ required: true, message: "Required" }]}>
          <Input style={{ width: 90 }} />
        </Form.Item>
        <Form.Item name="end" label="To (optional)">
          <Input style={{ width: 90 }} />
        </Form.Item>
      </div>
      <Form.Item name="verified_on" label="Checked against the text on">
        <Input type="date" style={{ width: 150 }} />
      </Form.Item>
      <Form.Item
        name="proposition"
        label="What it stands for, in your own words"
        rules={[{ required: true, message: "State the proposition" }]}
      >
        <Input.TextArea rows={3} />
      </Form.Item>
      <Form.Item name="quote" label="Short quotation (optional)">
        <Input.TextArea rows={2} maxLength={1000} />
      </Form.Item>
      <div className="u5-form-actions">
        <Button type="primary" htmlType="submit" loading={save.isPending}>
          Add pinpoint
        </Button>
      </div>
    </Form>
  );
}

/** Cite one of the authority's pinpoints on an allegation or argument in this proceeding. */
export function CitePinpointForm({ code, authority, pinpointId, onPinpoint, onDone }: {
  code: string;
  authority: AuthorityDetail;
  pinpointId?: number;
  onPinpoint: (id: number | undefined) => void;
  onDone?: () => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [claim, setClaim] = useState<string | undefined>();
  const [argument, setArgument] = useState<number | undefined>();
  const [role, setRole] = useState<PinpointRole>("supporting");
  const [note, setNote] = useState("");
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
  });
  const args = useQuery({
    queryKey: ["arguments", code, claim],
    queryFn: () => api<ArgumentRow[]>(`proceedings/${code}/arguments?claim=${claim}`),
    enabled: !!claim,
  });
  const save = useMutation({
    mutationFn: () => attachPinpoint(code, pinpointId!, { role, note, ...(argument ? { argument_id: argument } : { claim }) }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["authority", code] });
      qc.invalidateQueries({ queryKey: ["authorities", code] });
      qc.invalidateQueries({ queryKey: ["brief", code] });
      message.success("Cited");
      setNote("");
      onDone?.();
    },
    onError: (e: Error) => message.error(e.message),
  });
  return (
    <Form layout="vertical" className="u5-form" onFinish={() => pinpointId && claim && save.mutate()}>
      <Form.Item label="Pinpoint" required>
        <Select
          aria-label="Pinpoint"
          placeholder="Choose a pinpoint"
          value={pinpointId}
          onChange={onPinpoint}
          options={authority.pinpoints.map((p) => ({ value: p.id, label: `${p.label} — ${p.proposition.slice(0, 80)}` }))}
        />
      </Form.Item>
      <Form.Item label="Allegation" required>
        <Select
          showSearch
          aria-label="Allegation"
          optionFilterProp="label"
          value={claim}
          onChange={(v) => {
            setClaim(v);
            setArgument(undefined);
          }}
          options={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
        />
      </Form.Item>
      <Form.Item label="Argument (optional: otherwise the allegation itself)">
        <Select
          allowClear
          aria-label="Argument"
          disabled={!claim}
          value={argument}
          onChange={setArgument}
          options={(args.data ?? []).map((a) => ({ value: a.id, label: `${a.side_label}: ${a.title}` }))}
        />
      </Form.Item>
      <Form.Item label="Role">
        <Select aria-label="Role" value={role} onChange={setRole} options={PINPOINT_ROLES} style={{ width: 180 }} />
      </Form.Item>
      <Form.Item label="Note (optional)">
        <Input.TextArea aria-label="Note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
      </Form.Item>
      <div className="u5-form-actions">
        <Button type="primary" htmlType="submit" disabled={!pinpointId || !claim} loading={save.isPending}>
          Cite in {code}
        </Button>
      </div>
    </Form>
  );
}
