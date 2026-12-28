import { UploadOutlined } from "@caseorg/ui/icons";
import { Radio, Select, Upload } from "antd";
import type { UploadFile } from "antd";
import type { EvidenceRow } from "@caseorg/api-client/api";
import type { DocumentTypeOption } from "./types";

interface Props {
  fid: string;
  sourceMode: "upload" | "existing" | "paper";
  setSourceMode: (mode: "upload" | "existing" | "paper") => void;
  fileList: UploadFile[];
  setFileList: (files: UploadFile[]) => void;
  evidenceLabel: string;
  setEvidenceLabel: (label: string) => void;
  evidenceRows: EvidenceRow[] | undefined;
  selectedType: DocumentTypeOption | undefined;
  displayLabel: string;
  setDisplayLabel: (label: string) => void;
}

/** Where the document comes from: a new file, one already in the case, or paper only. */
export function DocumentSourceFields({
  fid, sourceMode, setSourceMode, fileList, setFileList, evidenceLabel, setEvidenceLabel, evidenceRows, selectedType,
  displayLabel, setDisplayLabel,
}: Props) {
  return (
    <>
      <div className="reg-field">
        <span className="reg-field-label">Document source</span>
        <Radio.Group
          aria-label="Document source"
          value={sourceMode}
          onChange={(e) => setSourceMode(e.target.value)}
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
              const found = evidenceRows?.find((e) => e.label === v);
              if (found && !displayLabel) setDisplayLabel(found.title);
            }}
            placeholder="Search by EV-label or filename…"
            filterOption={(input, opt) => (opt?.label as string).toLowerCase().includes(input.toLowerCase())}
            options={(evidenceRows ?? []).map((e) => ({
              value: e.label,
              label: `${e.label} · ${e.title}`,
            }))}
          />
        </div>
      )}
    </>
  );
}
