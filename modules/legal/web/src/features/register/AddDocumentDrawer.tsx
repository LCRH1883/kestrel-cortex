import { formatDate } from "@caseorg/ui/time/zoneTime";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Drawer, Input, Select } from "antd";
import type { UploadFile } from "antd";
import { useEffect, useId, useState } from "react";
import { Link } from "react-router-dom";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { EMPTY_PARTY_SELECTION, PartySelectionSelect } from "@caseorg/ui/parties/PartySelections";
import { ANSWERS, BRANCH_OF, BRANCHES, DATE_KINDS, VERSION_STATUSES } from "./addDocumentOptions";
import { createRegisterFamily } from "./api";
import { uploadToVault } from "./courtFileUpload";
import { DocumentSourceFields } from "./DocumentSourceFields";
import { DocumentTypeField } from "./DocumentTypeField";
import type { DocumentTypeItem, DocumentTypeOption, RegisterFamilyDetail, RegisterItem } from "./types";
import { useAddDocumentQueries } from "./useAddDocumentQueries";
import { useDocumentTypeOptions } from "./useDocumentTypeOptions";
import { useNewDocumentType } from "./useNewDocumentType";
import { WhoFiledField } from "./WhoFiledField";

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
  const newType = useNewDocumentType(queryClient, setDocTypeCode, onDocumentTypeCreated);
  const { addedTypes, setShowNewTypeForm, setNewTypeError } = newType;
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

  const { docTypes, groupsQuery, sourceEmailQuery, evidence } = useAddDocumentQueries({
    code, open, sourceMode, prefillEvidence, prefillCorrespondence,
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
      setDeemedDateNote(source.sent_date ? `Sent by you by email on ${formatDate(source.sent_date)}.` : "");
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

  const types = useDocumentTypeOptions(docTypes.data, addedTypes);

  const selectedType: DocumentTypeOption | undefined = types.catalogueTypes.find((t) => t.code === docTypeCode);

  function chooseType(v: string) {
    setDocTypeCode(v);
    types.setTypeSearch("");
    if (BRANCH_OF[v]) setBranch(BRANCH_OF[v]);
    else if (BRANCH_OF[docTypeCode] === branch) setBranch("main");
    // A response answers a pleading: preselect the newest one it can answer (still changeable).
    const answers = ANSWERS[v];
    if (answers && relatedFamilyId == null) {
      const target = existingFamilies
        .filter((f) => answers.includes(f.doc_type.code))
        .sort((a, b) => (b.meaningful_date ?? "").localeCompare(a.meaningful_date ?? "") || b.id - a.id)[0];
      if (target) setRelatedFamilyId(target.id);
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

        <DocumentTypeField
          fid={fid}
          docTypeCode={docTypeCode}
          selectedType={selectedType}
          types={types}
          newType={newType}
          onChoose={chooseType}
        />

        <WhoFiledField filedBy={filedBy} setFiledBy={setFiledBy} parties={parties} setFilers={setFilers} />

        <DocumentSourceFields
          fid={fid}
          sourceMode={sourceMode}
          setSourceMode={setSourceMode}
          fileList={fileList}
          setFileList={setFileList}
          evidenceLabel={evidenceLabel}
          setEvidenceLabel={setEvidenceLabel}
          evidenceRows={evidence.data}
          selectedType={selectedType}
          displayLabel={displayLabel}
          setDisplayLabel={setDisplayLabel}
        />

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
              options={BRANCHES}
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
