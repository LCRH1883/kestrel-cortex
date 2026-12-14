import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Drawer, Input, Select, Space } from "antd";
import { useEffect, useState } from "react";
import {
  CHANNEL_OPTIONS,
  CLASSIFICATION_OPTIONS,
  createCaseCorrespondence,
  DELIVERY_OPTIONS,
  DIRECTION_OPTIONS,
  STATUS_OPTIONS,
  type CaseCorrespondenceEntry,
  type LetterTemplate,
  type ParticipantRef,
  type RecipientDirectory,
} from "./api";
import { ParticipantPicker } from "./ParticipantPicker";

export function NewCorrespondenceDrawer({
  code,
  open,
  onClose,
  directory,
  templates,
  initialTemplate,
  onCreated,
}: {
  code: string;
  open: boolean;
  onClose: () => void;
  directory?: RecipientDirectory;
  templates: LetterTemplate[];
  initialTemplate?: LetterTemplate | null;
  onCreated: (entry: CaseCorrespondenceEntry) => void;
}) {
  const { message } = AntApp.useApp();
  const qc = useQueryClient();

  const [templateId, setTemplateId] = useState<number | null>(null);
  const [channel, setChannel] = useState("letter");
  const [direction, setDirection] = useState("outgoing");
  const [deliveryMethod, setDeliveryMethod] = useState("letter");
  const [classification, setClassification] = useState("none");
  const [classificationLabel, setClassificationLabel] = useState("");
  const [status, setStatus] = useState("draft");
  const [subject, setSubject] = useState("");
  const [correspondenceDate, setCorrespondenceDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [fromList, setFromList] = useState<ParticipantRef[]>([]);
  const [toList, setToList] = useState<ParticipantRef[]>([]);
  const [ccList, setCcList] = useState<ParticipantRef[]>([]);
  const [bodyText, setBodyText] = useState("");
  const [notes, setNotes] = useState("");

  function applyTemplate(tpl: LetterTemplate) {
    setTemplateId(tpl.id);
    if (tpl.default_classification) setClassification(tpl.default_classification);
    if (tpl.default_classification === "other" && tpl.default_classification_label) {
      setClassificationLabel(tpl.default_classification_label);
    }
    if (tpl.default_delivery_method) setDeliveryMethod(tpl.default_delivery_method);
    if (tpl.subject_template && !subject) setSubject(tpl.subject_template);
    setBodyText(tpl.body_template || "");
    if (tpl.target_group) {
      setToList([{ kind: "group", id: tpl.target_group.id, name: tpl.target_group.name, role_label: "Group" }]);
    } else if (tpl.target_party) {
      setToList([{ kind: "person", id: tpl.target_party.id, name: tpl.target_party.name }]);
    }
  }

  useEffect(() => {
    if (!open) return;
    setTemplateId(null);
    setChannel("letter");
    setDirection("outgoing");
    setDeliveryMethod("letter");
    setClassification("none");
    setClassificationLabel("");
    setStatus("draft");
    setSubject("");
    setCorrespondenceDate(new Date().toISOString().slice(0, 10));
    setFromList([]);
    setToList([]);
    setCcList([]);
    setBodyText("");
    setNotes("");
    if (initialTemplate) {
      applyTemplate(initialTemplate);
    }
  }, [open, initialTemplate]); // eslint-disable-line react-hooks/exhaustive-deps

  const createMut = useMutation({
    mutationFn: () =>
      createCaseCorrespondence(code, {
        channel,
        direction,
        delivery_method: deliveryMethod,
        subject: subject.trim(),
        classification,
        classification_label: classification === "other" ? classificationLabel.trim() : "",
        status,
        from_entries: fromList,
        to_entries: toList,
        cc_entries: ccList,
        correspondence_date: correspondenceDate || null,
        template_id: templateId,
        body_text: bodyText,
        notes: notes.trim(),
      }),
    onSuccess: (created) => {
      void qc.invalidateQueries({ queryKey: ["case-correspondence", code] });
      message.success("Correspondence created");
      onCreated(created);
      onClose();
    },
    onError: (err: Error) => message.error(err.message),
  });

  return (
    <Drawer
      title="New correspondence"
      open={open}
      onClose={onClose}
      width={620}
      extra={
        <Space>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            type="primary"
            loading={createMut.isPending}
            disabled={!subject.trim()}
            onClick={() => createMut.mutate()}
          >
            Create
          </Button>
        </Space>
      }
    >
      <div style={{ display: "grid", gap: 12 }}>
        {templates.length > 0 && (
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Start from letter template (optional)</div>
            <Select
              allowClear
              style={{ width: "100%" }}
              placeholder="Choose a saved template…"
              value={templateId}
              options={templates.map((t) => ({ value: t.id, label: t.name }))}
              onChange={(id) => {
                setTemplateId(id ?? null);
                const tpl = templates.find((t) => t.id === id);
                if (tpl) applyTemplate(tpl);
              }}
            />
          </div>
        )}

        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8 }}>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Channel</div>
            <Select style={{ width: "100%" }} value={channel} onChange={setChannel} options={[...CHANNEL_OPTIONS]} />
          </div>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Direction</div>
            <Select style={{ width: "100%" }} value={direction} onChange={setDirection} options={[...DIRECTION_OPTIONS]} />
          </div>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Initial stage</div>
            <Select style={{ width: "100%" }} value={status} onChange={setStatus} options={[...STATUS_OPTIONS]} />
          </div>
        </div>

        <div
          style={{
            padding: 10,
            borderRadius: 6,
            border: "1px solid var(--border, #e5e7eb)",
            display: "grid",
            gap: 10,
          }}
        >
          <div>
            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>From</div>
            <ParticipantPicker
              directory={directory}
              value={fromList}
              onChange={setFromList}
              label="From participants"
              placeholder="Select sender (party group, party, counsel, or other)…"
            />
          </div>
          <div>
            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>To</div>
            <ParticipantPicker
              directory={directory}
              value={toList}
              onChange={setToList}
              label="To participants"
              placeholder="Choose recipients"
            />
          </div>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Cc (optional)</div>
            <ParticipantPicker
              directory={directory}
              value={ccList}
              onChange={setCcList}
              label="Cc participants"
              placeholder="Optional copy recipients…"
            />
          </div>
        </div>

        <div>
          <div style={{ fontSize: 12, marginBottom: 4 }}>Subject</div>
          <Input
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            placeholder="Subject of correspondence"
          />
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8 }}>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Classification</div>
            <Select
              style={{ width: "100%" }}
              value={classification}
              onChange={setClassification}
              options={CLASSIFICATION_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
            />
          </div>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Date</div>
            <Input
              type="date"
              value={correspondenceDate}
              onChange={(e) => setCorrespondenceDate(e.target.value)}
            />
          </div>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Delivery method</div>
            <Select
              style={{ width: "100%" }}
              value={deliveryMethod}
              onChange={setDeliveryMethod}
              options={[...DELIVERY_OPTIONS]}
            />
          </div>
        </div>

        {classification === "other" && (
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Custom classification label</div>
            <Input
              value={classificationLabel}
              onChange={(e) => setClassificationLabel(e.target.value)}
              placeholder="Classification label"
            />
          </div>
        )}

        <div>
          <div style={{ fontSize: 12, marginBottom: 4 }}>Letter / correspondence body</div>
          <Input.TextArea
            rows={8}
            value={bodyText}
            onChange={(e) => setBodyText(e.target.value)}
            placeholder="Write the draft text here, or leave blank if uploading a signed PDF/Word copy after creating."
          />
        </div>

        <div>
          <div style={{ fontSize: 12, marginBottom: 4 }}>Internal notes (not printed in .docx)</div>
          <Input.TextArea
            rows={2}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Organizing notes, delivery method, or next steps…"
          />
        </div>
      </div>
    </Drawer>
  );
}
