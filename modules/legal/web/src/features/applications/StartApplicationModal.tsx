import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Checkbox, Input, Modal, Select } from "antd";
import { useEffect, useState } from "react";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { groupsApi, groupsQueryKey, type PartySelection } from "@caseorg/ui/parties/api";
import { PartyPicker } from "@caseorg/ui/parties/PartyPicker";
import { PartySelect } from "@caseorg/ui/parties/PartySelect";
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
  const [respondents, setRespondents] = useState<PartySelection>({ party_ids: [], group_ids: [] });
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
    setRespondents({ party_ids: [], group_ids: [] });
    setBroughtByOtherSide(false);
    setNotes("");
    setError(null);
  }, [open]);

  const groups = useQuery({ queryKey: groupsQueryKey(code), queryFn: () => groupsApi.list(code), enabled: open });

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
        respondent_ids: respondents.party_ids,
        respondent_group_ids: respondents.group_ids,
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
            placeholder="Application title"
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

        <div className="apps-field">
          <label className="apps-field-label" htmlFor="app-start-applicant">
            Applicant
          </label>
          <PartySelect id="app-start-applicant" parties={parties} value={applicantId} onChange={setApplicantId} placeholder="Choose the applicant" />
        </div>

        <div className="apps-field">
          <span className="apps-field-label">Against (respondents)</span>
          <PartyPicker
            label="Against"
            groups={groups.data ?? []}
            parties={parties}
            value={respondents}
            onChange={setRespondents}
          />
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
