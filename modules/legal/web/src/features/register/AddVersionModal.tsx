import { UploadOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Checkbox, Input, Modal, Radio, Segmented, Select, Upload } from "antd";
import type { UploadFile } from "antd";
import { useEffect, useState } from "react";
import { api, csrfHeader, type EvidenceRow, type ImportResponse } from "@caseorg/api-client/api";
import { addRegisterVersion } from "./api";
import type { RegisterFamilyDetail } from "./types";

const ROLES = [
  {
    value: "amended",
    label: "Add an amended document",
    hint: "A newly filed or served amended version (e.g. Amended Notice of Civil Claim).",
  },
  {
    value: "stamped_copy",
    label: "Add a copy of this version",
    hint: "Registry-stamped copy, served copy, OCR scan, or duplicate received by email.",
  },
  {
    value: "supplement",
    label: "Add a supplement or correction",
    hint: "Particulars, supplementary schedule, errata, or corrected page.",
  },
  {
    value: "proposed",
    label: "Save a proposed draft",
    hint: "Draft amendment or proposed order (does not replace the current filed version).",
  },
];

async function uploadFile(file: File, proceeding: string, title: string): Promise<ImportResponse> {
  const form = new FormData();
  form.append("file", file);
  form.append("proceeding", proceeding);
  form.append("request_id", crypto.randomUUID().replace(/-/g, ""));
  form.append("method", "filed");
  if (title.trim()) form.append("title", title.trim());
  const res = await fetch("/api/imports", {
    method: "POST",
    headers: { "X-CSRFToken": csrfHeader() },
    body: form,
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ?? `Upload failed (${res.status})`);
  return body as ImportResponse;
}

interface Props {
  code: string;
  family: RegisterFamilyDetail;
  open: boolean;
  onClose: () => void;
  onSaved: (updated: RegisterFamilyDetail) => void;
}

export function AddVersionModal({ code, family, open, onClose, onSaved }: Props) {
  const queryClient = useQueryClient();
  const [role, setRole] = useState("amended");
  const [sourceMode, setSourceMode] = useState<"upload" | "existing" | "paper">("upload");
  const [fileList, setFileList] = useState<UploadFile[]>([]);
  const [evidenceLabel, setEvidenceLabel] = useState("");
  const [corrLabel, setCorrLabel] = useState("");
  const [meaningfulDate, setMeaningfulDate] = useState("");
  const [dateKind, setDateKind] = useState("filed");
  const [status, setStatus] = useState("active");
  const [makeCurrent, setMakeCurrent] = useState(true);
  const [summary, setSummary] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The modal stays mounted between uses (and across families), so start each opening fresh.
  useEffect(() => {
    if (!open) return;
    setRole("amended");
    setSourceMode("upload");
    setFileList([]);
    setEvidenceLabel("");
    setCorrLabel("");
    setMeaningfulDate("");
    setDateKind("filed");
    setStatus("active");
    setMakeCurrent(true);
    setSummary("");
    setError(null);
  }, [open, family.id]);

  const evidence = useQuery({
    queryKey: ["evidence", code],
    queryFn: () => api<EvidenceRow[]>(`proceedings/${code}/evidence`),
    enabled: open && sourceMode === "existing",
  });

  async function submit() {
    setError(null);
    setBusy(true);
    try {
      let evLabel = sourceMode === "existing" ? evidenceLabel.trim() : "";
      let evVer: number | undefined;
      if (sourceMode === "upload") {
        const first = fileList[0]?.originFileObj as File | undefined;
        if (!first) {
          setError("Choose a file or switch to Existing file / Paper only.");
          setBusy(false);
          return;
        }
        const up = await uploadFile(first, code, `${family.display_label} (${role})`);
        evLabel = up.label;
        evVer = up.version.number;
      }
      const updated = await addRegisterVersion(code, family.id, {
        role,
        evidence_label: evLabel || undefined,
        evidence_version: evVer,
        source_correspondence_label: corrLabel.trim() || undefined,
        meaningful_date: meaningfulDate || null,
        date_kind: meaningfulDate ? dateKind : "unknown",
        status: role === "proposed" ? "proposed" : status,
        make_current: role === "proposed" ? false : makeCurrent,
        summary,
      });
      queryClient.invalidateQueries({ queryKey: ["register", code] });
      queryClient.invalidateQueries({ queryKey: ["court-timeline", code] });
      onSaved(updated);
      setFileList([]);
      setSummary("");
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={open}
      onCancel={onClose}
      onOk={submit}
      confirmLoading={busy}
      title={`Versions & related documents — ${family.display_label}`}
      okText="Add version"
      width={560}
      destroyOnHidden
    >
      <div className="reg-form-grid">
        {error && <Alert type="error" showIcon title={error} />}

        <div className="reg-field">
          <span className="reg-field-label">What are you adding?</span>
          <Radio.Group
            value={role}
            onChange={(e) => {
              const r = e.target.value;
              setRole(r);
              setMakeCurrent(r === "amended" || r === "supplement");
            }}
            style={{ display: "grid", gap: 6 }}
          >
            {ROLES.map((r) => (
              <Radio key={r.value} value={r.value}>
                <strong>{r.label}</strong>
                <div className="muted" style={{ fontSize: 12 }}>{r.hint}</div>
              </Radio>
            ))}
          </Radio.Group>
        </div>

        <Segmented
          block
          size="small"
          value={sourceMode}
          onChange={(v) => setSourceMode(v as "upload" | "existing" | "paper")}
          options={[
            { value: "upload", label: "Upload file" },
            { value: "existing", label: "Existing / attachment" },
            { value: "paper", label: "Paper only" },
          ]}
        />

        {sourceMode === "upload" && (
          <div className="reg-upload">
          <Upload.Dragger
            maxCount={1}
            fileList={fileList}
            beforeUpload={() => false}
            onChange={({ fileList: fl }) => setFileList(fl.slice(-1))}
          >
            <p style={{ margin: 4 }}>
              <UploadOutlined /> Drop file or click to select
            </p>
          </Upload.Dragger>
          </div>
        )}

        {sourceMode === "existing" && (
          <Select
            showSearch
            value={evidenceLabel || undefined}
            onChange={setEvidenceLabel}
            placeholder="Pick an evidence item or correspondence attachment…"
            filterOption={(input, opt) => (opt?.label as string).toLowerCase().includes(input.toLowerCase())}
            options={(evidence.data ?? []).map((e) => ({ value: e.label, label: `${e.label} · ${e.title}` }))}
          />
        )}

        <div className="reg-form-row2">
          <div className="reg-field">
            <span className="reg-field-label">Date (optional)</span>
            <Input type="date" value={meaningfulDate} onChange={(e) => setMeaningfulDate(e.target.value)} />
          </div>
          <div className="reg-field">
            <span className="reg-field-label">Date kind</span>
            <Select
              value={dateKind}
              onChange={setDateKind}
              options={[
                { value: "filed", label: "Filed" },
                { value: "served", label: "Served" },
                { value: "received", label: "Received (correspondence)" },
                { value: "dated", label: "Dated" },
              ]}
            />
          </div>
        </div>

        <div className="reg-form-row2">
          <div className="reg-field">
            <span className="reg-field-label">Status</span>
            <Select
              value={status}
              onChange={setStatus}
              options={[
                { value: "active", label: "Current" },
                { value: "draft", label: "Draft" },
                { value: "proposed", label: "Proposed" },
                { value: "historical", label: "Historical" },
              ]}
            />
          </div>
          <div className="reg-field">
            <span className="reg-field-label">Received in correspondence (optional)</span>
            <Input value={corrLabel} onChange={(e) => setCorrLabel(e.target.value)} placeholder="e.g. EV-0024" />
          </div>
        </div>

        {role !== "proposed" && (
          <Checkbox checked={makeCurrent} onChange={(e) => setMakeCurrent(e.target.checked)}>
            Make this the current governing version in the register
          </Checkbox>
        )}

        <div className="reg-field">
          <span className="reg-field-label">What changed / summary</span>
          <Input.TextArea
            autoSize={{ minRows: 2, maxRows: 4 }}
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
            placeholder="e.g. Added ¶14–16 and revised relief sought; served by email."
          />
        </div>
      </div>
    </Modal>
  );
}
