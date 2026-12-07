import { useQueryClient } from "@tanstack/react-query";
import { Alert, Checkbox, Input, Modal, Select } from "antd";
import { useEffect, useState } from "react";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { createApplication } from "./api";
import { ROUTE_OPTIONS, type ApplicationDetail, type ApplicationRoute } from "./types";

interface Props {
  code: string;
  open: boolean;
  onClose: () => void;
  parties: ProceedingParty[];
  onCreated?: (app: ApplicationDetail) => void;
}

const DEFAULT_RULE_PROFILE_DATE = "2026-10-01";

export function StartApplicationModal({ code, open, onClose, parties, onCreated }: Props) {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState("");
  const [route, setRoute] = useState<ApplicationRoute>("rule_8_1");
  const [ruleProfileDate, setRuleProfileDate] = useState(DEFAULT_RULE_PROFILE_DATE);
  const [applicantId, setApplicantId] = useState<number | null>(null);
  const [respondentIds, setRespondentIds] = useState<number[]>([]);
  const [broughtByOtherSide, setBroughtByOtherSide] = useState(false);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setTitle("");
    setRoute("rule_8_1");
    setRuleProfileDate(DEFAULT_RULE_PROFILE_DATE);
    setApplicantId(null);
    setRespondentIds([]);
    setBroughtByOtherSide(false);
    setNotes("");
    setError(null);
  }, [open]);

  const partyOptions = parties.map((p) => ({
    value: p.id,
    label: `${p.name}${p.role_label ? ` (${p.role_label})` : ""}`,
  }));

  async function handleSubmit() {
    if (!title.trim()) {
      setError("Enter a title for this application.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      const created = await createApplication(code, {
        title: title.trim(),
        route,
        rule_profile_date: ruleProfileDate.trim() || null,
        applicant_id: applicantId,
        respondent_ids: respondentIds,
        brought_by_other_side: broughtByOtherSide,
        notes: notes.trim() || undefined,
      });
      await queryClient.invalidateQueries({ queryKey: ["applications", code] });
      onCreated?.(created);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start application.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={open}
      title="Start application"
      okText="Start application"
      confirmLoading={busy}
      onOk={handleSubmit}
      onCancel={onClose}
      width={560}
      destroyOnHidden
    >
      <div className="apps-modal-stack">
        {error && <Alert type="error" title={error} showIcon />}

        <div className="apps-field">
          <label className="apps-field-label" htmlFor="app-start-title">
            Title
          </label>
          <Input
            id="app-start-title"
            placeholder="e.g. Application for document production"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            autoFocus
          />
        </div>

        <div className="apps-form-grid">
          <div className="apps-field">
            <label className="apps-field-label" htmlFor="app-start-route">
              Procedural route
            </label>
            <Select
              id="app-start-route"
              value={route}
              onChange={(v) => setRoute(v)}
              options={ROUTE_OPTIONS}
            />
          </div>

          <div className="apps-field">
            <label className="apps-field-label" htmlFor="app-start-profile-date">
              Rule profile date
            </label>
            <Input
              id="app-start-profile-date"
              type="date"
              value={ruleProfileDate}
              onChange={(e) => setRuleProfileDate(e.target.value)}
            />
          </div>
        </div>

        <div className="apps-form-grid">
          <div className="apps-field">
            <label className="apps-field-label">Applicant</label>
            <Select
              allowClear
              placeholder="Select applicant…"
              value={applicantId ?? undefined}
              onChange={(v) => setApplicantId(v ?? null)}
              options={partyOptions}
            />
          </div>

          <div className="apps-field">
            <label className="apps-field-label">Respondents</label>
            <Select
              mode="multiple"
              allowClear
              placeholder="Select respondents…"
              value={respondentIds}
              onChange={(vals) => setRespondentIds(vals)}
              options={partyOptions}
            />
          </div>
        </div>

        <Checkbox
          checked={broughtByOtherSide}
          onChange={(e) => setBroughtByOtherSide(e.target.checked)}
        >
          Brought by opposing / other side
        </Checkbox>

        <div className="apps-field">
          <label className="apps-field-label" htmlFor="app-start-notes">
            Notes
          </label>
          <Input.TextArea
            id="app-start-notes"
            rows={3}
            placeholder="Strategy notes, deadlines, or context…"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </div>
      </div>
    </Modal>
  );
}
