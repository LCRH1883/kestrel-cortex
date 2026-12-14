import { PlusOutlined, UploadOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Drawer, Input, Segmented, Select, Upload } from "antd";
import type { UploadFile } from "antd";
import { useEffect, useId, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, apiUrl, csrfHeader, type EvidenceRow, type ImportResponse, type ProceedingParty } from "@caseorg/api-client/api";
import { groupsApi } from "@caseorg/ui/parties/api";
import { EMPTY_PARTY_SELECTION, PartySelectionSelect } from "@caseorg/ui/parties/PartySelections";
import { createDocumentType, createRegisterFamily, listDocumentTypes } from "./api";
import type { DocumentTypeItem, DocumentTypeOption, RegisterFamilyDetail, RegisterItem } from "./types";

const DOCUMENT_CLASSES = [
  { value: "pleadings", label: "1. Pleadings and originating documents" },
  { value: "applications", label: "2. Applications and hearing arrangements" },
  { value: "evidence", label: "3. Evidence and discovery" },
  { value: "management", label: "4. Case management, service and registry" },
  { value: "argument", label: "5. Written argument and legal authorities" },
  { value: "records", label: "6. Trial and hearing records" },
  { value: "decisions", label: "7. Decisions, orders and directions" },
  { value: "resolution", label: "8. Resolution, costs and post-judgment" },
];

const DATE_KINDS = [
  { value: "filed", label: "Filed" },
  { value: "served", label: "Served" },
  { value: "sworn", label: "Sworn / affirmed" },
  { value: "received", label: "Received (correspondence / delivery)" },
  { value: "issued", label: "Issued" },
  { value: "pronounced", label: "Pronounced" },
  { value: "entered", label: "Entered" },
  { value: "dated", label: "Dated" },
];

const VERSION_STATUSES = [
  { value: "active", label: "Current" },
  { value: "draft", label: "Draft" },
  { value: "proposed", label: "Proposed" },
  { value: "returned", label: "Returned by registry" },
  { value: "superseded", label: "Superseded" },
  { value: "historical", label: "Historical" },
  { value: "withdrawn", label: "Withdrawn" },
];

async function uploadToVault(file: File, proceeding: string, title: string, method: string): Promise<ImportResponse> {
  const form = new FormData();
  form.append("file", file);
  form.append("proceeding", proceeding);
  form.append("request_id", crypto.randomUUID().replace(/-/g, ""));
  form.append("method", method);
  // A court document lives under Court documents, not in the evidence list.
  form.append("placed_in", "court_documents");
  if (title.trim()) form.append("title", title.trim());
  const res = await fetch(apiUrl("imports"), {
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
  open: boolean;
  onClose: () => void;
  parties: ProceedingParty[];
  existingFamilies: RegisterItem[];
  prefillEvidence?: string | null;
  prefillCorrespondence?: string | null;
  onCreated: (family: RegisterFamilyDetail) => void;
  onDocumentTypeCreated?: (docType: DocumentTypeItem) => void;
  /** A file dropped on the screen: chosen as the upload. */
  droppedFile?: File | null;
}

/** Which pleadings each response type answers, for preselecting "Related document". */
const ANSWERS: Record<string, string[]> = {
  response_civil_claim: ["nocc"],
  response_counterclaim: ["counterclaim"],
  response_third_party: ["third_party_notice"],
  reply_pleading: ["response_civil_claim", "response_counterclaim", "response_third_party"],
  response_petition: ["petition"],
  application_response: ["notice_of_application"],
};

export function AddDocumentDrawer({
  code,
  open,
  onClose,
  parties,
  existingFamilies,
  prefillEvidence,
  prefillCorrespondence,
  onCreated,
  onDocumentTypeCreated,
  droppedFile,
}: Props) {
  const queryClient = useQueryClient();
  const [sourceMode, setSourceMode] = useState<"upload" | "existing" | "paper">(
    prefillEvidence ? "existing" : "upload",
  );
  const [fileList, setFileList] = useState<UploadFile[]>([]);
  const [evidenceLabel, setEvidenceLabel] = useState<string>(prefillEvidence ?? "");
  const [corrLabel, setCorrLabel] = useState<string>(prefillCorrespondence ?? "");
  // Ties each field label to its control, so screen readers name the control.
  const fid = useId();
  const [docTypeCode, setDocTypeCode] = useState<string>("other_unclassified");
  const [addedTypes, setAddedTypes] = useState<DocumentTypeItem[]>([]);
  const [showNewTypeForm, setShowNewTypeForm] = useState(false);
  const [newTypeName, setNewTypeName] = useState("");
  const [newTypeClass, setNewTypeClass] = useState("pleadings");
  const [newTypeFormNumber, setNewTypeFormNumber] = useState("");
  const [newTypeRuleRef, setNewTypeRuleRef] = useState("");
  const [newTypeAliases, setNewTypeAliases] = useState("");
  const [creatingType, setCreatingType] = useState(false);
  const [newTypeError, setNewTypeError] = useState<string | null>(null);
  const [displayLabel, setDisplayLabel] = useState("");
  const [officialTitle, setOfficialTitle] = useState("");
  const [filers, setFilers] = useState(EMPTY_PARTY_SELECTION);
  const [filedBy, setFiledBy] = useState<"" | "us" | "other">("");
  const [relatedFamilyId, setRelatedFamilyId] = useState<number | null>(null);
  const [dateUnknown, setDateUnknown] = useState(false);
  const [meaningfulDate, setMeaningfulDate] = useState("");
  const [deemedDateNote, setDeemedDateNote] = useState("");
  const [dateKind, setDateKind] = useState("filed");
  const [status, setStatus] = useState("active");
  const [branch, setBranch] = useState("main");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const docTypes = useQuery({
    queryKey: ["document-types"],
    queryFn: () => listDocumentTypes(),
    enabled: open,
  });

  const groupsQuery = useQuery({
    queryKey: ["party-groups", code],
    queryFn: () => groupsApi.list(code),
    enabled: open && !!code,
  });

  const sourceEmailQuery = useQuery({
    queryKey: ["correspondence", code, prefillCorrespondence],
    queryFn: () =>
      api<{
        deemed_received_date?: string | null;
        deemed_received_note?: string;
        deemed_received_rolled?: boolean;
        direction?: string;
        sent_date?: string | null;
      }>(`proceedings/${encodeURIComponent(code)}/correspondence/${encodeURIComponent(prefillCorrespondence!)}`),
    enabled: open && !!code && !!prefillCorrespondence,
  });

  const evidence = useQuery({
    queryKey: ["evidence", code, "all"],
    queryFn: () => api<EvidenceRow[]>(`proceedings/${code}/evidence?area=all`),
    enabled: open && (sourceMode === "existing" || !!prefillEvidence),
  });

  useEffect(() => {
    if (!open) {
      setShowNewTypeForm(false);
      setNewTypeError(null);
      setDeemedDateNote("");
      return;
    }
    setError(null);
    if (prefillEvidence) {
      setSourceMode("existing");
      setEvidenceLabel(prefillEvidence);
      setCorrLabel(prefillCorrespondence ?? "");
      if (prefillCorrespondence) {
        setDateKind("received");
        setStatus("active");
        setDateUnknown(false);
      }
    } else {
      setSourceMode("upload");
      setEvidenceLabel("");
      setCorrLabel("");
    }
  }, [open, prefillEvidence, prefillCorrespondence]);

  useEffect(() => {
    if (!open || !droppedFile) return;
    setSourceMode("upload");
    setFileList([
      { uid: `drop-${Date.now()}`, name: droppedFile.name, size: droppedFile.size, type: droppedFile.type,
        originFileObj: droppedFile as UploadFile["originFileObj"] },
    ]);
    setDisplayLabel((cur) => cur || droppedFile.name.replace(/\.[^.]+$/, ""));
  }, [open, droppedFile]);

  useEffect(() => {
    if (!open || !prefillCorrespondence || !sourceEmailQuery.data) return;
    const source = sourceEmailQuery.data;
    // Mail you sent was served on the day you sent it; mail you received counts from its deemed receipt date.
    if (source.direction === "outgoing") {
      if (source.sent_date && !meaningfulDate) {
        setMeaningfulDate(source.sent_date);
        setDateKind("served");
        setDateUnknown(false);
      }
      setDeemedDateNote(source.sent_date ? `Sent by you by email on ${source.sent_date}.` : "");
      return;
    }
    const deemedDate = source.deemed_received_date;
    if (deemedDate && !meaningfulDate) {
      setMeaningfulDate(deemedDate);
      setDateKind("received");
      setDateUnknown(false);
    }
    if (source.deemed_received_note) {
      setDeemedDateNote(source.deemed_received_note);
    }
  }, [open, prefillCorrespondence, sourceEmailQuery.data]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!prefillEvidence || !evidence.data || displayLabel) return;
    const found = evidence.data.find((e) => e.label === prefillEvidence);
    if (found?.title) setDisplayLabel(found.title);
  }, [prefillEvidence, evidence.data, displayLabel]);

  const catalogueTypes = useMemo(() => {
    const byCode = new Map<string, DocumentTypeOption>();
    for (const dt of docTypes.data ?? []) {
      byCode.set(dt.code, dt);
    }
    for (const dt of addedTypes) {
      byCode.set(dt.code, dt);
    }
    return Array.from(byCode.values());
  }, [docTypes.data, addedTypes]);

  const [typeSearch, setTypeSearch] = useState("");

  const typeOptions = useMemo(() => {
    const groups = new Map<string, { label: string; options: { value: string; label: string; search: string }[] }>();
    for (const dt of catalogueTypes) {
      const gKey = `${dt.home_class}. ${dt.home_class_label}`;
      if (!groups.has(gKey)) groups.set(gKey, { label: gKey, options: [] });
      const formTag = dt.form_number ? ` (Form ${dt.form_number})` : "";
      groups.get(gKey)!.options.push({
        value: dt.code,
        label: `${dt.name}${formTag}`,
        search: `${dt.name} ${dt.form_number} ${dt.form_number ? `form ${dt.form_number}` : ""} ${dt.aliases.join(" ")} ${dt.home_class_label}`.toLowerCase(),
      });
    }
    return Array.from(groups.values());
  }, [catalogueTypes]);

  // While searching, show one flat list ranked so Enter picks the best match: an exact form
  // number ("Form 1" / "1") first, then names starting with the text, then everything else.
  const searchedTypeOptions = useMemo(() => {
    const q = typeSearch.trim().toLowerCase().replace(/\s+/g, " ");
    if (!q) return null;
    const formQ = q.replace(/^form\s*/, "");
    const rank = (dt: DocumentTypeOption) => {
      const form = (dt.form_number ?? "").toLowerCase();
      if (formQ && form === formQ) return 0;
      if (dt.name.toLowerCase().startsWith(q)) return 1;
      if (dt.aliases.some((a) => a.toLowerCase().startsWith(q))) return 2;
      return 3;
    };
    return catalogueTypes
      .map((dt) => {
        const form = dt.form_number ? `form ${dt.form_number}` : "";
        const search = `${dt.name} ${dt.form_number} ${form} ${dt.aliases.join(" ")} ${dt.home_class_label}`.toLowerCase();
        return { dt, r: rank(dt), hit: search.includes(q) };
      })
      .filter((x) => x.r < 3 || x.hit)
      .sort(
        (a, b) =>
          a.r - b.r || Number(!!a.dt.is_custom) - Number(!!b.dt.is_custom) || a.dt.name.localeCompare(b.dt.name),
      )
      .map(({ dt }) => ({
        value: dt.code,
        label: `${dt.name}${dt.form_number ? ` (Form ${dt.form_number})` : ""}`,
      }));
  }, [catalogueTypes, typeSearch]);

  const selectedType: DocumentTypeOption | undefined = catalogueTypes.find((t) => t.code === docTypeCode);

  function resetNewTypeForm() {
    setNewTypeName("");
    setNewTypeClass("pleadings");
    setNewTypeFormNumber("");
    setNewTypeRuleRef("");
    setNewTypeAliases("");
    setNewTypeError(null);
  }

  async function handleCreateDocumentType() {
    const trimmedName = newTypeName.trim();
    if (!trimmedName) {
      setNewTypeError("Enter a document type name.");
      return;
    }
    setNewTypeError(null);
    setCreatingType(true);
    try {
      const aliases = newTypeAliases
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean);
      const created = await createDocumentType({
        name: trimmedName,
        doc_class: newTypeClass,
        form_number: newTypeFormNumber.trim() || undefined,
        rule_reference: newTypeRuleRef.trim() || undefined,
        aliases: aliases.length ? aliases : undefined,
      });
      setAddedTypes((prev) => [...prev.filter((item) => item.code !== created.code), created]);
      queryClient.setQueryData<DocumentTypeOption[]>(["document-types"], (prev) => {
        if (!prev) return [created];
        return prev.some((item) => item.code === created.code)
          ? prev.map((item) => (item.code === created.code ? created : item))
          : [...prev, created];
      });
      onDocumentTypeCreated?.(created);
      setDocTypeCode(created.code);
      resetNewTypeForm();
      setShowNewTypeForm(false);
    } catch (e) {
      setNewTypeError((e as Error).message);
    } finally {
      setCreatingType(false);
    }
  }

  async function submit() {
    setError(null);
    setBusy(true);
    try {
      let linkedLabel = sourceMode === "existing" ? evidenceLabel.trim() : "";
      let linkedVersion: number | undefined;

      if (sourceMode === "upload") {
        const first = fileList[0]?.originFileObj as File | undefined;
        if (!first) {
          setError("Choose a file to upload, or switch to Existing file or Paper only.");
          setBusy(false);
          return;
        }
        const method = selectedType?.home_class === 5 ? "own_records" : "filed";
        const uploaded = await uploadToVault(first, code, displayLabel || first.name, method);
        linkedLabel = uploaded.label;
        linkedVersion = uploaded.version.number;
      } else if (sourceMode === "existing" && !linkedLabel) {
        setError("Choose an existing evidence item or correspondence attachment.");
        setBusy(false);
        return;
      }

      const created = await createRegisterFamily(code, {
        doc_type_code: docTypeCode,
        display_label: displayLabel.trim() || undefined,
        official_title: officialTitle.trim() || undefined,
        ...filers,
        filed_by: filedBy,
        related_family_id: relatedFamilyId,
        branch,
        is_paper_only: sourceMode === "paper",
        notes,
        evidence_label: linkedLabel || undefined,
        evidence_version: linkedVersion,
        source_correspondence_label: corrLabel.trim() || undefined,
        meaningful_date: dateUnknown ? null : meaningfulDate || null,
        date_kind: dateUnknown ? "unknown" : dateKind,
        status,
      });

      queryClient.invalidateQueries({ queryKey: ["register", code] });

      void queryClient.invalidateQueries({ queryKey: ["pleadings", code] });
      queryClient.invalidateQueries({ queryKey: ["court-timeline", code] });
      queryClient.invalidateQueries({ queryKey: ["evidence", code] });
      // Start the next document from a clean form (type, party, date and links included).
      setFileList([]);
      setDisplayLabel("");
      setOfficialTitle("");
      setNotes("");
      setDocTypeCode("other_unclassified");
      setFilers(EMPTY_PARTY_SELECTION);
      setFiledBy("");
      setRelatedFamilyId(null);
      setDateUnknown(false);
      setMeaningfulDate("");
      setDeemedDateNote("");
      setDateKind("filed");
      setStatus("active");
      setBranch("main");
      setEvidenceLabel("");
      setCorrLabel("");
      onCreated(created);
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Drawer
      open={open}
      onClose={onClose}
      size={480}
      title="Add document to register"
      styles={{ body: { padding: "12px 16px" } }}
      extra={
        <Button type="primary" size="small" loading={busy} onClick={submit}>
          Add to register
        </Button>
      }
    >
      <div className="reg-form-grid">
        {error && <Alert type="error" showIcon title={error} />}

        {prefillCorrespondence && (
          <Alert
            type="info"
            showIcon
            title={`Registering from correspondence ${prefillCorrespondence}`}
            description={
              <>
                <div>
                  Provenance back to the parent email or letter will be preserved on the register and court process
                  timeline.
                </div>
                {deemedDateNote && (sourceEmailQuery.data?.direction === "outgoing" ? (
                  <div style={{ marginTop: 4 }}>
                    <strong>Served date auto-filled:</strong> {deemedDateNote}
                  </div>
                ) : (
                  <div style={{ marginTop: 4 }}>
                    <strong>Received date auto-filled:</strong> {deemedDateNote}{" "}
                    <Link to="/settings/correspondence-receipt">(adjust cutoff in Settings)</Link>
                  </div>
                ))}
              </>
            }
          />
        )}

        <div className="reg-field">
          <label className="reg-field-label" htmlFor={`${fid}-type`}>Document type (BC Supreme Court 8-class catalogue)</label>
          <div className="reg-doctype-row">
            <Select<string, { value?: string; label: string; options?: { value: string; label: string }[] }>
              id={`${fid}-type`}
              style={{ flex: 1, minWidth: 0 }}
              showSearch
              // While searching, drop the selected value: antd keeps the active option on the
              // selected one, so Enter would re-pick it instead of the best-ranked match.
              value={typeSearch ? undefined : docTypeCode}
              onChange={(v) => {
                setDocTypeCode(v);
                setTypeSearch("");
                // A response answers a pleading: preselect the newest one it can answer (still changeable).
                const answers = ANSWERS[v];
                if (answers && relatedFamilyId == null) {
                  const target = existingFamilies
                    .filter((f) => answers.includes(f.doc_type.code))
                    .sort((a, b) => (b.meaningful_date ?? "").localeCompare(a.meaningful_date ?? "") || b.id - a.id)[0];
                  if (target) setRelatedFamilyId(target.id);
                }
              }}
              options={searchedTypeOptions ?? typeOptions}
              searchValue={typeSearch}
              classNames={{ popup: { root: "reg-doctype-popup" } }}
              onSearch={(text) => {
                setTypeSearch(text);
                // The list keeps the scroll offset of the grouped catalogue; show the best match.
                requestAnimationFrame(() =>
                  document.querySelector(".reg-doctype-popup .ant-select-dropdown-list-holder")?.scrollTo(0, 0),
                );
              }}
              onBlur={() => setTypeSearch("")}
              filterOption={false}
            />
            <Button
              size="small"
              icon={<PlusOutlined />}
              onClick={() => {
                setNewTypeError(null);
                setShowNewTypeForm((v) => !v);
              }}
            >
              New document type
            </Button>
          </div>
          {selectedType && (
            <span className="muted" style={{ fontSize: 12 }}>
              Class {selectedType.home_class}: {selectedType.home_class_label}
              {selectedType.form_number ? ` · Form ${selectedType.form_number}` : ""}
              {selectedType.is_custom ? " · Custom" : ""}
            </span>
          )}
          {showNewTypeForm && (
            <div className="reg-doctype-inline">
              <div className="reg-doctype-inline-head">
                <span>Create custom document type</span>
                <Button
                  size="small"
                  type="text"
                  onClick={() => {
                    resetNewTypeForm();
                    setShowNewTypeForm(false);
                  }}
                >
                  Cancel
                </Button>
              </div>
              {newTypeError && <Alert type="error" showIcon title={newTypeError} />}
              <div className="reg-field">
                <label className="reg-field-label" htmlFor={`${fid}-new-type-name`}>Name</label>
                <Input
                  id={`${fid}-new-type-name`}
                  size="small"
                  value={newTypeName}
                  onChange={(e) => setNewTypeName(e.target.value)}
                  placeholder="Document type name"
                />
              </div>
              <div className="reg-field">
                <label className="reg-field-label" htmlFor={`${fid}-new-type-class`}>Class</label>
                <Select
                  id={`${fid}-new-type-class`}
                  size="small"
                  value={newTypeClass}
                  onChange={setNewTypeClass}
                  options={DOCUMENT_CLASSES}
                />
              </div>
              <div className="reg-form-row2">
                <div className="reg-field">
                  <label className="reg-field-label" htmlFor={`${fid}-new-type-form`}>Form number (optional)</label>
                  <Input
                    id={`${fid}-new-type-form`}
                    size="small"
                    value={newTypeFormNumber}
                    onChange={(e) => setNewTypeFormNumber(e.target.value)}
                    placeholder="e.g. 33.01"
                  />
                </div>
                <div className="reg-field">
                  <label className="reg-field-label" htmlFor={`${fid}-new-type-rule`}>Rule reference (optional)</label>
                  <Input
                    id={`${fid}-new-type-rule`}
                    size="small"
                    value={newTypeRuleRef}
                    onChange={(e) => setNewTypeRuleRef(e.target.value)}
                    placeholder="e.g. Rule 7-1"
                  />
                </div>
              </div>
              <div className="reg-field">
                <label className="reg-field-label" htmlFor={`${fid}-new-type-aliases`}>Aliases (optional, comma-separated)</label>
                <Input
                  id={`${fid}-new-type-aliases`}
                  size="small"
                  value={newTypeAliases}
                  onChange={(e) => setNewTypeAliases(e.target.value)}
                  placeholder="Alternate names separated by commas"
                />
              </div>
              <div className="reg-doctype-inline-actions">
                <Button
                  size="small"
                  type="primary"
                  loading={creatingType}
                  onClick={handleCreateDocumentType}
                >
                  Create &amp; select
                </Button>
              </div>
            </div>
          )}
        </div>

        <div className="reg-field">
          <span className="reg-field-label">Who filed it</span>
          <Segmented
            aria-label="Who filed it"
            block
            size="small"
            value={filedBy || "unknown"}
            onChange={(v) => {
              const next = v === "unknown" ? "" : (v as "us" | "other");
              setFiledBy(next);
              if (next) {
                const otherPartyIds = new Set(parties.filter((p) => p.side !== (next === "us" ? "ours" : "opposing")).map((p) => p.id));
                setFilers((current) => ({ ...current, party_ids: current.party_ids.filter((id) => !otherPartyIds.has(id)) }));
              }
            }}
            options={[
              { value: "us", label: "Us" },
              { value: "other", label: "Another party" },
              { value: "unknown", label: "Not stated" },
            ]}
          />
          <span className="muted" style={{ fontSize: 12 }}>
            Known before the parties are recorded; it decides which side the parties in the pleading are on.
          </span>
        </div>

        <div className="reg-field">
          <span className="reg-field-label">Document source</span>
          <Segmented
            aria-label="Document source"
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
        </div>

        {sourceMode === "upload" && (
          // Own block: as a bare grid item the upload wrapper is inline, so the chosen-file
          // line overflowed onto the next field's label.
          <div className="reg-upload">
          <Upload.Dragger
            maxCount={1}
            fileList={fileList}
            beforeUpload={() => false}
            onChange={({ fileList: fl }) => {
              setFileList(fl.slice(-1));
              // A chosen document type names the entry better than a file name ("nocc"); the file name only
              // helps while the type is still "Other / classify later".
              const typed = selectedType && selectedType.code !== "other_unclassified";
              if (!displayLabel && !typed && fl[0]?.name) setDisplayLabel(fl[0].name.replace(/\.[^.]+$/, ""));
            }}
          >
            <p style={{ margin: "4px 0" }}>
              <UploadOutlined /> Drop PDF, email, Word, or image here
            </p>
            <p className="muted" style={{ margin: 0, fontSize: 12 }}>
              Stored write-once in the evidence vault and assigned only to this case (never linked cases automatically).
              Upload time is never used as the filing date.
            </p>
          </Upload.Dragger>
          </div>
        )}

        {sourceMode === "existing" && (
          <div className="reg-field">
            <label className="reg-field-label" htmlFor={`${fid}-evidence`}>Evidence item or correspondence attachment</label>
            <Select
              id={`${fid}-evidence`}
              showSearch
              value={evidenceLabel || undefined}
              onChange={(v) => {
                setEvidenceLabel(v);
                const found = evidence.data?.find((e) => e.label === v);
                if (found && !displayLabel) setDisplayLabel(found.title);
              }}
              placeholder="Search by EV-label or filename…"
              filterOption={(input, opt) => (opt?.label as string).toLowerCase().includes(input.toLowerCase())}
              options={(evidence.data ?? []).map((e) => ({
                value: e.label,
                label: `${e.label} · ${e.title}`,
              }))}
            />
          </div>
        )}

        <div className="reg-field">
          <label className="reg-field-label" htmlFor={`${fid}-label`}>Working label</label>
          <Input
            id={`${fid}-label`}
            value={displayLabel}
            onChange={(e) => setDisplayLabel(e.target.value)}
            placeholder={selectedType ? selectedType.name : "Document title"}
          />
        </div>

        <div className="reg-field">
          <label className="reg-field-label" htmlFor={`${fid}-official-title`}>Official court title (optional)</label>
          <Input
            id={`${fid}-official-title`}
            value={officialTitle}
            onChange={(e) => setOfficialTitle(e.target.value)}
            placeholder="Exact title printed on the document"
          />
        </div>

        <div className="reg-form-row2">
          <div className="reg-field">
            <label className="reg-field-label" htmlFor={`${fid}-filers`}>Filed / sent by</label>
            <PartySelectionSelect
              id={`${fid}-filers`}
              label="Filed / sent by"
              parties={parties}
              groups={groupsQuery.data ?? []}
              value={filers}
              onChange={setFilers}
            />
          </div>
          <div className="reg-field">
            <label className="reg-field-label" htmlFor={`${fid}-status`}>Version status</label>
            <Select id={`${fid}-status`} value={status} onChange={setStatus} options={VERSION_STATUSES} />
          </div>
        </div>

        <div className="reg-field">
          <Checkbox checked={dateUnknown} onChange={(e) => setDateUnknown(e.target.checked)}>
            Filing / document date unknown (show in Undated group)
          </Checkbox>
        </div>

        {!dateUnknown && (
          <div className="reg-form-row2">
            <div className="reg-field">
              <label className="reg-field-label" htmlFor={`${fid}-date`}>Date</label>
              <Input id={`${fid}-date`} type="date" value={meaningfulDate} onChange={(e) => setMeaningfulDate(e.target.value)} />
            </div>
            <div className="reg-field">
              <label className="reg-field-label" htmlFor={`${fid}-date-kind`}>Date kind</label>
              <Select id={`${fid}-date-kind`} value={dateKind} onChange={setDateKind} options={DATE_KINDS} />
            </div>
          </div>
        )}

        <div className="reg-form-row2">
          <div className="reg-field">
            <label className="reg-field-label" htmlFor={`${fid}-correspondence`}>Source correspondence (optional)</label>
            <Input
              id={`${fid}-correspondence`}
              value={corrLabel}
              onChange={(e) => setCorrLabel(e.target.value)}
              placeholder="Evidence label"
            />
          </div>
          <div className="reg-field">
            <label className="reg-field-label" htmlFor={`${fid}-branch`}>Procedural branch</label>
            <Select
              id={`${fid}-branch`}
              value={branch}
              onChange={setBranch}
              options={[
                { value: "main", label: "Main action" },
                { value: "counterclaim", label: "Counterclaim" },
                { value: "third_party", label: "Third-party claim" },
                { value: "petition", label: "Petition" },
                { value: "application", label: "Application" },
                { value: "appeal", label: "Appeal / review" },
                { value: "other", label: "Other" },
              ]}
            />
          </div>
        </div>

        {existingFamilies.length > 0 && (
          <div className="reg-field">
            <label className="reg-field-label" htmlFor={`${fid}-related`}>Related document / application (optional)</label>
            <Select
              id={`${fid}-related`}
              allowClear
              showSearch
              value={relatedFamilyId ?? undefined}
              onChange={(v) => setRelatedFamilyId(v ?? null)}
              placeholder="Related application or order"
              filterOption={(input, opt) => (opt?.label as string).toLowerCase().includes(input.toLowerCase())}
              options={existingFamilies.map((f) => ({ value: f.id, label: f.display_label }))}
            />
          </div>
        )}

        <div className="reg-field">
          <label className="reg-field-label" htmlFor={`${fid}-notes`}>Notes</label>
          <Input.TextArea
            id={`${fid}-notes`}
            autoSize={{ minRows: 2, maxRows: 4 }}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Procedural notes, delivery context, or follow-up"
          />
        </div>
      </div>
    </Drawer>
  );
}
