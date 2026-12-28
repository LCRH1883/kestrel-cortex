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
import { today } from "./requestsApi";
import "./letters.css";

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
  const [correspondenceDate, setCorrespondenceDate] = useState(() => today());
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
    setCorrespondenceDate(today());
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
      size={620}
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
      <div className="letter-form">
        {templates.length > 0 && (
          <div className="letter-field">
            <span>Start from letter template (optional)</span>
            <Select aria-label="Start from letter template (optional)"
              allowClear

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

        <div className="letter-form-row">
          <div className="letter-field">
            <span>Channel</span>
            <Select aria-label="Channel" value={channel} onChange={setChannel} options={[...CHANNEL_OPTIONS]} />
          </div>
          <div className="letter-field">
            <span>Direction</span>
            <Select aria-label="Direction" value={direction} onChange={setDirection} options={[...DIRECTION_OPTIONS]} />
          </div>
          <div className="letter-field">
            <span>Initial stage</span>
            <Select aria-label="Initial stage" value={status} onChange={setStatus} options={[...STATUS_OPTIONS]} />
          </div>
        </div>

        <div className="letter-group">
          <div className="letter-field">
            <span>From</span>
            <ParticipantPicker
              directory={directory}
              value={fromList}
              onChange={setFromList}
              label="From participants"
              placeholder="Select sender (party group, party, counsel, or other)…"
            />
          </div>
          <div className="letter-field">
            <span>To</span>
            <ParticipantPicker
              directory={directory}
              value={toList}
              onChange={setToList}
              label="To participants"
              placeholder="Choose recipients"
            />
          </div>
          <div className="letter-field">
            <span>Cc (optional)</span>
            <ParticipantPicker
              directory={directory}
              value={ccList}
              onChange={setCcList}
              label="Cc participants"
              placeholder="Optional copy recipients…"
            />
          </div>
        </div>

        <div className="letter-field">
          <span>Subject</span>
          <Input aria-label="Subject"
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            placeholder="Subject of correspondence"
          />
        </div>

        <div className="letter-form-row">
          <div className="letter-field">
            <span>Classification</span>
            <Select aria-label="Classification"

              value={classification}
              onChange={setClassification}
              options={CLASSIFICATION_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
            />
          </div>
          <div className="letter-field">
            <span>Date</span>
            <Input aria-label="Date"
              type="date"
              value={correspondenceDate}
              onChange={(e) => setCorrespondenceDate(e.target.value)}
            />
          </div>
          <div className="letter-field">
            <span>Delivery method</span>
            <Select aria-label="Delivery method"

              value={deliveryMethod}
              onChange={setDeliveryMethod}
              options={[...DELIVERY_OPTIONS]}
            />
          </div>
        </div>

        {classification === "other" && (
          <div className="letter-field">
            <span>Custom classification label</span>
            <Input aria-label="Custom classification label"
              value={classificationLabel}
              onChange={(e) => setClassificationLabel(e.target.value)}
              placeholder="Classification label"
            />
          </div>
        )}

        <div className="letter-field">
          <span>Letter / correspondence body</span>
          <Input.TextArea aria-label="Letter / correspondence body"
            rows={8}
            value={bodyText}
            onChange={(e) => setBodyText(e.target.value)}
            placeholder="Write the draft text here, or leave blank if uploading a signed PDF/Word copy after creating."
          />
        </div>

        <div className="letter-field">
          <span>Internal notes (not printed in .docx)</span>
          <Input.TextArea aria-label="Internal notes (not printed in .docx)"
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
