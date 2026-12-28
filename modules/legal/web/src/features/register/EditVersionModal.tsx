import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Checkbox, Input, Modal, Select } from "antd";
import { useEffect, useId, useState } from "react";
import { api, type EvidenceRow } from "@caseorg/api-client/api";
import { updateRegisterVersion } from "./api";
import type { RegisterFamilyDetail, RegisterVersion } from "./types";

const ROLES = [
  ["primary_text", "Primary document"],
  ["filed_copy", "Filed copy"],
  ["stamped_copy", "Registry-stamped copy"],
  ["signed_copy", "Signed copy"],
  ["better_scan", "Improved scan / OCR copy"],
  ["redaction", "Redacted copy"],
  ["amended", "Amended document"],
  ["supplement", "Supplement"],
  ["correction", "Correction"],
  ["proposed", "Proposed draft"],
].map(([value, label]) => ({ value, label }));

const DATE_KINDS = [
  ["filed", "Filed"],
  ["served", "Served"],
  ["received", "Received"],
  ["sent", "Sent"],
  ["signed", "Signed"],
  ["sworn", "Sworn / affirmed"],
  ["issued", "Issued"],
  ["pronounced", "Pronounced"],
  ["entered", "Entered"],
  ["dated", "Dated"],
].map(([value, label]) => ({ value, label }));

const STATUSES = [
  ["active", "Current"],
  ["draft", "Draft"],
  ["proposed", "Proposed"],
  ["superseded", "Superseded"],
  ["historical", "Historical"],
  ["returned", "Returned by registry"],
  ["withdrawn", "Withdrawn"],
].map(([value, label]) => ({ value, label }));

interface Props {
  code: string;
  family: RegisterFamilyDetail;
  version: RegisterVersion | null;
  onClose: () => void;
  onSaved: (updated: RegisterFamilyDetail) => void;
}

/** Correct a recorded version: its kind, date, status, summary, where it was received and (while no paragraphs are
 * mapped to it) which file it is. */
export function EditVersionModal({ code, family, version, onClose, onSaved }: Props) {
  const queryClient = useQueryClient();
  const fid = useId();
  const [role, setRole] = useState("");
  const [date, setDate] = useState("");
  const [dateKind, setDateKind] = useState("filed");
  const [status, setStatus] = useState("active");
  const [makeCurrent, setMakeCurrent] = useState(false);
  const [summary, setSummary] = useState("");
  const [title, setTitle] = useState("");
  const [corrLabel, setCorrLabel] = useState("");
  const [fileLabel, setFileLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!version) return;
    setRole(version.role);
    setDate(version.meaningful_date ?? "");
    setDateKind(version.date_kind === "unknown" ? "filed" : version.date_kind);
    setStatus(version.status);
    setMakeCurrent(false);
    setSummary(version.summary);
    setTitle(version.title ?? "");
    setCorrLabel(version.source_correspondence?.label ?? "");
    setFileLabel(version.evidence?.label ?? "");
    setError(null);
  }, [version]);

  const fileLocked = (version?.paragraph_count ?? 0) > 0;
  const evidence = useQuery({
    queryKey: ["evidence", code, "all"],
    queryFn: () => api<EvidenceRow[]>(`proceedings/${code}/evidence?area=all`),
    enabled: !!version && !fileLocked,
  });

  async function submit() {
    if (!version) return;
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, unknown> = {
        role,
        meaningful_date: date || null,
        date_kind: date ? dateKind : "unknown",
        status,
        summary,
        title,
        source_correspondence_label: corrLabel.trim(),
      };
      if (makeCurrent) body.make_current = true;
      if (!fileLocked && fileLabel !== (version.evidence?.label ?? "")) body.evidence_label = fileLabel;
      const updated = await updateRegisterVersion(code, family.id, version.id, body);
      queryClient.invalidateQueries({ queryKey: ["register", code] });
      queryClient.invalidateQueries({ queryKey: ["court-timeline", code] });
      onSaved(updated);
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={!!version}
      onCancel={onClose}
      onOk={submit}
      confirmLoading={busy}
      title={version ? `Edit v${version.version_number} — ${family.display_label}` : ""}
      okText="Save changes"
      width={560}
      destroyOnHidden
    >
      <div className="reg-form-grid">
        {error && <Alert type="error" showIcon title={error} />}
        <div className="reg-form-row2">
          <div className="reg-field">
            <label className="reg-field-label" htmlFor={`${fid}-role`}>
              Kind
            </label>
            <Select id={`${fid}-role`} value={role} onChange={setRole} options={ROLES} />
          </div>
          <div className="reg-field">
            <label className="reg-field-label" htmlFor={`${fid}-status`}>
              Status
            </label>
            <Select id={`${fid}-status`} value={status} onChange={setStatus} options={STATUSES} />
          </div>
        </div>
        <div className="reg-form-row2">
          <div className="reg-field">
            <label className="reg-field-label" htmlFor={`${fid}-date`}>
              Date
            </label>
            <Input id={`${fid}-date`} type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </div>
          <div className="reg-field">
            <label className="reg-field-label" htmlFor={`${fid}-kind`}>
              Date kind
            </label>
            <Select id={`${fid}-kind`} value={dateKind} onChange={setDateKind} options={DATE_KINDS} disabled={!date} />
          </div>
        </div>
        <div className="reg-field">
          <label className="reg-field-label" htmlFor={`${fid}-file`}>
            File
          </label>
          <Select
            id={`${fid}-file`}
            showSearch
            allowClear
            disabled={fileLocked}
            value={fileLabel || undefined}
            onChange={(v) => setFileLabel(v ?? "")}
            placeholder="Paper only (no file)"
            filterOption={(input, opt) => String(opt?.label ?? "").toLowerCase().includes(input.toLowerCase())}
            options={[
              ...(version?.evidence?.label && !(evidence.data ?? []).some((e) => e.label === version.evidence?.label)
                ? [{ value: version.evidence.label, label: `${version.evidence.label} · ${version.evidence.title ?? ""}` }]
                : []),
              ...(evidence.data ?? []).map((e) => ({ value: e.label, label: `${e.label} · ${e.title}` })),
            ]}
          />
          {fileLocked && (
            <span className="muted" style={{ fontSize: 12 }}>
              {version?.paragraph_count} paragraphs are mapped to this file, so it can't be changed here.
            </span>
          )}
        </div>
        <div className="reg-field">
          <label className="reg-field-label" htmlFor={`${fid}-corr`}>
            Received in correspondence
          </label>
          <Input id={`${fid}-corr`} value={corrLabel} onChange={(e) => setCorrLabel(e.target.value)} placeholder="Evidence label" />
        </div>
        {version && !version.is_current && role !== "supplement" && (
          <Checkbox checked={makeCurrent} onChange={(e) => setMakeCurrent(e.target.checked)}>
            Make this the current governing version
          </Checkbox>
        )}
        <div className="reg-field">
          <label className="reg-field-label" htmlFor={`${fid}-title`}>
            Title printed on this version
          </label>
          <Input id={`${fid}-title`} value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div className="reg-field">
          <label className="reg-field-label" htmlFor={`${fid}-summary`}>
            What changed / summary
          </label>
          <Input.TextArea
            id={`${fid}-summary`}
            autoSize={{ minRows: 2, maxRows: 4 }}
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
          />
        </div>
      </div>
    </Modal>
  );
}
