import { UploadOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Checkbox, Input, Modal, Radio, Select, Upload } from "antd";
import type { UploadFile } from "antd";
import { useEffect, useState } from "react";
import { api, type EvidenceRow } from "@caseorg/api-client/api";
import { uploadCourtFile } from "./courtFileUpload";
import { addRegisterVersion } from "./api";
import { amendedTitle } from "./amendedTitle";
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
    value: "correction",
    label: "Add a corrected version",
    hint: "The whole document again with a mistake fixed. The filed one stays on the record as it was.",
  },
  {
    value: "supplement",
    label: "Add a supplement",
    hint: "Particulars, a further schedule or a list of corrections. It is read together with the current version, which stays in force.",
  },
  {
    value: "proposed",
    label: "Save a proposed draft",
    hint: "Draft amendment or proposed order (does not replace the current filed version).",
  },
];

interface Props {
  code: string;
  family: RegisterFamilyDetail;
  open: boolean;
  onClose: () => void;
  onSaved: (updated: RegisterFamilyDetail) => void;
  /** A file dropped on the screen while this is open, or that opened it. */
  droppedFile?: File | null;
  /** The kind of version to start with (default: amended). */
  initialRole?: string;
}

/** The title a new version of this kind starts with; the user can change it. */
function titleFor(role: string, current: string): string {
  return role === "amended" ? amendedTitle(current) : current;
}

export function AddVersionModal({ code, family, open, onClose, onSaved, droppedFile, initialRole }: Props) {
  const queryClient = useQueryClient();
  const [role, setRole] = useState("amended");
  const [sourceMode, setSourceMode] = useState<"upload" | "existing" | "draft" | "paper">("upload");
  const [draftId, setDraftId] = useState<number | null>(null);
  const [fileList, setFileList] = useState<UploadFile[]>([]);
  const [evidenceLabel, setEvidenceLabel] = useState("");
  const [corrLabel, setCorrLabel] = useState("");
  const [meaningfulDate, setMeaningfulDate] = useState("");
  const [dateKind, setDateKind] = useState("filed");
  const [status, setStatus] = useState("active");
  const [makeCurrent, setMakeCurrent] = useState(true);
  const [summary, setSummary] = useState("");
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The modal stays mounted between uses (and across families), so start each opening fresh.
  useEffect(() => {
    if (!open) return;
    const start = initialRole ?? "amended";
    setRole(start);
    setSourceMode("upload");
    setDraftId(null);
    setFileList([]);
    setEvidenceLabel("");
    setCorrLabel("");
    setMeaningfulDate("");
    setDateKind("filed");
    setStatus("active");
    setMakeCurrent(!["proposed", "stamped_copy", "supplement"].includes(start));
    setSummary("");
    setTitle(titleFor(start, family.display_label));
    setError(null);
  }, [open, family.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!open || !droppedFile) return;
    setSourceMode("upload");
    setFileList([
      { uid: `drop-${Date.now()}`, name: droppedFile.name, size: droppedFile.size, type: droppedFile.type,
        originFileObj: droppedFile as UploadFile["originFileObj"] },
    ]);
  }, [open, droppedFile]);

  const evidence = useQuery({
    queryKey: ["evidence", code, "all"],
    queryFn: () => api<EvidenceRow[]>(`proceedings/${code}/evidence?area=all`),
    enabled: open && sourceMode === "existing",
  });

  const drafts = family.drafts ?? [];

  async function submit() {
    setError(null);
    setBusy(true);
    try {
      let evLabel = sourceMode === "existing" ? evidenceLabel.trim() : "";
      let evVer: number | undefined;
      if (sourceMode === "draft") {
        const d = drafts.find((x) => x.id === draftId);
        if (!d) {
          setError("Choose the draft to use.");
          setBusy(false);
          return;
        }
        evLabel = d.file.label;
        evVer = d.file.version ?? undefined;
      }
      if (sourceMode === "upload") {
        const first = fileList[0]?.originFileObj as File | undefined;
        if (!first) {
          setError("Choose a file or switch to Existing file / Paper only.");
          setBusy(false);
          return;
        }
        const up = await uploadCourtFile(first, code, title.trim() || `${family.display_label} (${role})`);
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
        make_current: role === "proposed" || role === "supplement" ? false : makeCurrent,
        summary,
        display_label: title.trim() || undefined,
      });
      queryClient.invalidateQueries({ queryKey: ["register", code] });
      void queryClient.invalidateQueries({ queryKey: ["pleadings", code] });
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
              setMakeCurrent(r === "amended" || r === "correction");
              // Keep a title the user typed; otherwise follow the kind ("Amended …" only for an amendment).
              if (title === titleFor(role, family.display_label)) setTitle(titleFor(r, family.display_label));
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

        <Radio.Group
          aria-label="Document source"
          value={sourceMode}
          onChange={(e) => setSourceMode(e.target.value)}
          options={[
            { value: "upload", label: "Upload file" },
            { value: "existing", label: "Existing / attachment" },
            ...(drafts.length ? [{ value: "draft", label: "A draft" }] : []),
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

        {sourceMode === "draft" && (
          <Select
            aria-label="Draft to use"
            value={draftId ?? undefined}
            onChange={(id: number) => {
              setDraftId(id);
              const d = drafts.find((x) => x.id === id);
              if (d && title === titleFor(role, family.display_label)) setTitle(d.title);
            }}
            placeholder="Choose a draft kept with this document…"
            options={drafts.map((d) => ({ value: d.id, label: `${d.title} · ${d.file.original_name}` }))}
          />
        )}

        {sourceMode === "existing" && (
          <Select aria-label="Evidence item or correspondence attachment"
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
            <Input aria-label="Date (optional)" type="date" value={meaningfulDate} onChange={(e) => setMeaningfulDate(e.target.value)} />
          </div>
          <div className="reg-field">
            <span className="reg-field-label">Date kind</span>
            <Select aria-label="Date kind"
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
            <Select aria-label="Status"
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
            <Input aria-label="Received in correspondence (optional)" value={corrLabel} onChange={(e) => setCorrLabel(e.target.value)} placeholder="Evidence label" />
          </div>
        </div>

        {role !== "proposed" && role !== "supplement" && (
          <Checkbox checked={makeCurrent} onChange={(e) => setMakeCurrent(e.target.checked)}>
            Make this the current governing version in the register
          </Checkbox>
        )}

        <div className="reg-field">
          <label className="reg-field-label" htmlFor="add-version-title">
            Title of this version
          </label>
          <Input
            id="add-version-title"
            value={title}
            maxLength={300}
            onChange={(e) => setTitle(e.target.value)}
            placeholder={family.display_label}
          />
          {role === "amended" && title === titleFor("amended", family.display_label) && (
            <span className="muted" style={{ fontSize: 12 }}>
              Filled in from “{family.display_label}”. Type over it to use another title.
            </span>
          )}
          {makeCurrent && role !== "proposed" && (
            <span className="muted" style={{ fontSize: 12 }}>
              The current version names the document; “{family.display_label}” stays findable as an earlier name.
            </span>
          )}
        </div>

        <div className="reg-field">
          <span className="reg-field-label">What changed / summary</span>
          <Input.TextArea aria-label="What changed / summary"
            autoSize={{ minRows: 2, maxRows: 4 }}
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
            placeholder="Summarise the changes and service details"
          />
        </div>
      </div>
    </Modal>
  );
}
