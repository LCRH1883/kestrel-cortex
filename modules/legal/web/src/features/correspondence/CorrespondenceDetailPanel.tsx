import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import {
  CheckCircleOutlined,
  DeleteOutlined,
  DownloadOutlined,
  EditOutlined,
  FolderAddOutlined,
  MailOutlined,
  PlusOutlined,
  UploadOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Divider, Input, Popconfirm, Select, Space, Tag, Tooltip } from "antd";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { correspondenceUrl, evidenceUrl, readerUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import {
  addCorrespondenceVersion,
  CLASSIFICATION_OPTIONS,
  correspondenceDownloadUrl,
  deleteCaseCorrespondence,
  getCaseCorrespondence,
  participantSummary,
  promoteCorrespondenceToEvidence,
  STATUS_OPTIONS,
  updateCaseCorrespondence,
  uploadCorrespondenceVersion,
  VERSION_STAGE_OPTIONS,
  type CaseCorrespondenceEntry,
  type CorrespondenceVersion,
  type RecipientDirectory,
} from "./api";
import { ParticipantPicker } from "./ParticipantPicker";

export function CorrespondenceDetailPanel({
  code,
  entryId,
  directory,
  onDeleted,
  onOpenExternal,
}: {
  code: string;
  entryId: number;
  directory?: RecipientDirectory;
  onDeleted: () => void;
  onOpenExternal?: (entry: CaseCorrespondenceEntry, version: CorrespondenceVersion, snapshot?: boolean) => void;
}) {
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);

  const detailQuery = useQuery({
    queryKey: ["case-correspondence", code, entryId],
    queryFn: () => getCaseCorrespondence(code, entryId),
    enabled: !!code && !!entryId,
  });
  const entry = detailQuery.data;

  const [editingParticipants, setEditingParticipants] = useState(false);
  const [fromList, setFromList] = useState(entry?.from_entries ?? []);
  const [toList, setToList] = useState(entry?.to_entries ?? []);
  const [ccList, setCcList] = useState(entry?.cc_entries ?? []);

  const [bodyText, setBodyText] = useState("");
  const [newVersionStage, setNewVersionStage] = useState<CorrespondenceVersion["stage"]>("draft");
  const [versionSummary, setVersionSummary] = useState("");
  const [datedOn, setDatedOn] = useState(() => new Date().toISOString().slice(0, 10));
  const [uploadStage, setUploadStage] = useState<CorrespondenceVersion["stage"]>("signed");

  useEffect(() => {
    if (!entry) return;
    setFromList(entry.from_entries ?? []);
    setToList(entry.to_entries ?? []);
    setCcList(entry.cc_entries ?? []);
    setBodyText(entry.body_text ?? "");
    setEditingParticipants(false);
  }, [entry?.id, entry?.updated_at]); // eslint-disable-line react-hooks/exhaustive-deps

  function invalidate() {
    void qc.invalidateQueries({ queryKey: ["case-correspondence", code] });
    void qc.invalidateQueries({ queryKey: ["case-correspondence", code, entryId] });
  }

  const updateMut = useMutation({
    mutationFn: (patch: Record<string, unknown>) => updateCaseCorrespondence(code, entryId, patch),
    onSuccess: () => {
      invalidate();
      message.success("Saved");
      setEditingParticipants(false);
    },
    onError: (err: Error) => message.error(err.message),
  });

  const addVersionMut = useMutation({
    mutationFn: () =>
      addCorrespondenceVersion(code, entryId, {
        stage: newVersionStage,
        body_snapshot: bodyText,
        dated_on: datedOn || null,
        summary: versionSummary.trim(),
      }),
    onSuccess: () => {
      invalidate();
      setVersionSummary("");
      message.success(newVersionStage === "signed" ? "Saved signed version" : "Saved new revision");
    },
    onError: (err: Error) => message.error(err.message),
  });

  const uploadMut = useMutation({
    mutationFn: (file: File) =>
      uploadCorrespondenceVersion(code, entryId, file, {
        stage: uploadStage,
        dated_on: datedOn || "",
        summary: versionSummary.trim(),
      }),
    onSuccess: () => {
      invalidate();
      setVersionSummary("");
      message.success("Uploaded correspondence version");
    },
    onError: (err: Error) => message.error(err.message),
  });

  const promoteMut = useMutation({
    mutationFn: () => promoteCorrespondenceToEvidence(code, entryId),
    onSuccess: (res) => {
      invalidate();
      void qc.invalidateQueries({ queryKey: ["evidence", code] });
      message.success(
        res.promoted_evidence ? `Copied to Evidence as ${res.promoted_evidence.label}` : "Marked as evidence",
      );
    },
    onError: (err: Error) => message.error(err.message),
  });

  const deleteMut = useMutation({
    mutationFn: () => deleteCaseCorrespondence(code, entryId),
    onSuccess: () => {
      invalidate();
      message.success("Deleted correspondence entry");
      onDeleted();
    },
    onError: (err: Error) => message.error(err.message),
  });

  if (detailQuery.isPending || !entry) {
    return <div style={{ padding: 16 }} className="muted">Loading…</div>;
  }

  const versions = entry.versions ?? [];
  const current = versions.find((v) => v.is_current) ?? versions.at(-1);

  return (
    <div style={{ display: "grid", gap: 10 }}>
      <PanelSection title="Correspondence details">
        <div style={{ display: "grid", gap: 8 }}>
          <div style={{ fontWeight: 600, fontSize: 14 }}>{entry.subject} <RecordLinks code={code} source={`letter:${entryId}`} /></div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
            <Tag>{entry.channel_label}</Tag>
            <Tag>{entry.direction_label}</Tag>
            <Tag>{entry.delivery_method_label}</Tag>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            <div>
              <div className="muted" style={{ fontSize: 11, marginBottom: 2 }}>Classification</div>
              <Select
                size="small"
                style={{ width: "100%" }}
                value={entry.classification}
                options={CLASSIFICATION_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
                onChange={(classification) => updateMut.mutate({ classification })}
              />
            </div>
            <div>
              <div className="muted" style={{ fontSize: 11, marginBottom: 2 }}>Stage / Status</div>
              <Select
                size="small"
                style={{ width: "100%" }}
                value={entry.status}
                options={[...STATUS_OPTIONS]}
                onChange={(status) => updateMut.mutate({ status })}
              />
            </div>
          </div>

          {entry.correspondence_date && (
            <div className="muted" style={{ fontSize: 12 }}>
              Date: <strong className="num">{entry.correspondence_date}</strong>
              {entry.signed_on ? ` · Signed ${entry.signed_on}` : ""}
              {entry.sent_on ? ` · Sent ${entry.sent_on}` : ""}
            </div>
          )}

          <Space wrap size={6}>
            <Button
              size="small"
              icon={<DownloadOutlined />}
              href={correspondenceDownloadUrl(code, entry.id)}
            >
              Download .docx
            </Button>
            {onOpenExternal && current && !(current.evidence && "restricted" in current.evidence) && (
              <Button size="small" icon={<EditOutlined />} onClick={() => onOpenExternal(entry, current)}>
                Open in Word / default app
              </Button>
            )}
            {entry.promoted_evidence ? (
              <Button
                size="small"
                icon={<CheckCircleOutlined />}
                onClick={() => navigate(evidenceUrl(code, entry.promoted_evidence!.label))}
              >
                Evidence copy {entry.promoted_evidence.label}
              </Button>
            ) : (
              <Tooltip title="Copy this letter into Evidence. It stays in Correspondence.">
                <Button
                  size="small"
                  icon={<FolderAddOutlined />}
                  loading={promoteMut.isPending}
                  onClick={() => promoteMut.mutate()}
                >
                  Convert to evidence
                </Button>
              </Tooltip>
            )}
            {entry.source_email && (
              <Button
                size="small"
                icon={<MailOutlined />}
                onClick={() => navigate(correspondenceUrl(code, entry.source_email!.label))}
              >
                Email {entry.source_email.label}
              </Button>
            )}
          </Space>
        </div>
      </PanelSection>

      <PanelSection
        title="From → To"
        extra={
          <Button size="small" type="link" onClick={() => setEditingParticipants((v) => !v)}>
            {editingParticipants ? "Cancel" : "Edit"}
          </Button>
        }
      >
        {!editingParticipants ? (
          <div style={{ display: "grid", gap: 4, fontSize: 13 }}>
            <div><strong>From:</strong> {participantSummary(entry.from_entries) || <span className="muted">—</span>}</div>
            <div><strong>To:</strong> {participantSummary(entry.to_entries) || <span className="muted">—</span>}</div>
            {entry.cc_entries.length > 0 && (
              <div><strong>Cc:</strong> {participantSummary(entry.cc_entries)}</div>
            )}
          </div>
        ) : (
          <div style={{ display: "grid", gap: 8 }}>
            <div>
              <div style={{ fontSize: 11, marginBottom: 2 }}>From</div>
              <ParticipantPicker directory={directory} value={fromList} onChange={setFromList} label="From" placeholder="Sender…" />
            </div>
            <div>
              <div style={{ fontSize: 11, marginBottom: 2 }}>To</div>
              <ParticipantPicker directory={directory} value={toList} onChange={setToList} label="To" placeholder="Recipient…" />
            </div>
            <div>
              <div style={{ fontSize: 11, marginBottom: 2 }}>Cc</div>
              <ParticipantPicker directory={directory} value={ccList} onChange={setCcList} label="Cc" placeholder="Cc…" />
            </div>
            <Button
              size="small"
              type="primary"
              loading={updateMut.isPending}
              onClick={() =>
                updateMut.mutate({
                  from_entries: fromList,
                  to_entries: toList,
                  cc_entries: ccList,
                })
              }
            >
              Save participants
            </Button>
          </div>
        )}
      </PanelSection>

      <PanelSection title={`Versions (${versions.length}) — drafts & signed copies`}>
        <div style={{ display: "grid", gap: 8 }}>
          {versions.map((v) => {
            const ev = v.evidence && "label" in v.evidence ? v.evidence : null;
            return (
              <div
                key={v.id}
                style={{
                  padding: "6px 8px",
                  borderRadius: 6,
                  border: "1px solid var(--border, #e5e7eb)",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 6,
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                    <strong className="num">v{v.version_number}</strong>
                    <Tag color={v.stage === "signed" ? "green" : v.stage === "draft" ? "gold" : "blue"}>
                      {v.stage_label}
                    </Tag>
                    {v.dated_on && <span className="muted num" style={{ fontSize: 11 }}>{v.dated_on}</span>}
                  </div>
                  {ev?.original_name && (
                    <div className="muted" style={{ fontSize: 11 }}>{ev.original_name}</div>
                  )}
                  {v.summary && (
                    <div className="muted" style={{ fontSize: 11 }}>{v.summary}</div>
                  )}
                </div>
                <Space size={4}>
                  {v.evidence && "restricted" in v.evidence ? (
                    <span className="muted">File unavailable in this case</span>
                  ) : ev ? (
                    <Button
                      size="small"
                      onClick={() => navigate(readerUrl(code, ev.label, ev.version))}
                    >
                      Read
                    </Button>
                  ) : v.has_body_snapshot ? (
                    <Button size="small" href={correspondenceDownloadUrl(code, entry.id, v.id)}>
                      .docx
                    </Button>
                  ) : (
                    <span className="muted">No saved text for this version</span>
                  )}
                  {onOpenExternal && ((!v.evidence && v.has_body_snapshot) || ev) && (
                    <Button size="small" onClick={() => onOpenExternal(entry, v, true)}>
                      Open
                    </Button>
                  )}
                </Space>
              </div>
            );
          })}

          <Divider style={{ margin: "6px 0" }} />

          <div style={{ display: "grid", gap: 6 }}>
            <div style={{ fontSize: 12, fontWeight: 600 }}>Upload signed PDF or edited .docx</div>
            <Space.Compact size="small" style={{ width: "100%" }}>
              <Select
                size="small"
                value={uploadStage}
                onChange={(v) => setUploadStage(v as CorrespondenceVersion["stage"])}
                options={[...VERSION_STAGE_OPTIONS]}
                style={{ width: 150 }}
              />
              <Button
                size="small"
                icon={<UploadOutlined />}
                loading={uploadMut.isPending}
                onClick={() => fileRef.current?.click()}
              >
                Upload file…
              </Button>
            </Space.Compact>
            <input
              ref={fileRef}
              type="file"
              style={{ display: "none" }}
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) uploadMut.mutate(file);
                e.target.value = "";
              }}
            />
          </div>

          <Divider style={{ margin: "6px 0" }} />

          <div style={{ display: "grid", gap: 6 }}>
            <div style={{ fontSize: 12, fontWeight: 600 }}>Edit body & save new version</div>
            <Input.TextArea
              rows={7}
              value={bodyText}
              onChange={(e) => setBodyText(e.target.value)}
              placeholder="Draft or revise letter text here…"
            />
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 }}>
              <Select
                size="small"
                value={newVersionStage}
                onChange={(v) => setNewVersionStage(v as CorrespondenceVersion["stage"])}
                options={[...VERSION_STAGE_OPTIONS]}
              />
              <Input size="small" type="date" value={datedOn} onChange={(e) => setDatedOn(e.target.value)} />
            </div>
            <Input
              size="small"
              placeholder="Version note (optional)"
              value={versionSummary}
              onChange={(e) => setVersionSummary(e.target.value)}
            />
            <Button
              size="small"
              type="primary"
              icon={<PlusOutlined />}
              loading={addVersionMut.isPending}
              onClick={() => addVersionMut.mutate()}
            >
              Save as v{versions.length + 1} ({newVersionStage})
            </Button>
          </div>
        </div>
      </PanelSection>

      <div style={{ padding: "0 12px 12px" }}>
        <Popconfirm title="Delete this letter?" onConfirm={() => deleteMut.mutate()}>
          <Button size="small" danger icon={<DeleteOutlined />} loading={deleteMut.isPending}>
            Delete entry
          </Button>
        </Popconfirm>
      </div>
    </div>
  );
}
