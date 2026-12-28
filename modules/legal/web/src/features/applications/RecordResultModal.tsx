import { PlusOutlined } from "@caseorg/ui/icons";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Modal, Select } from "antd";
import { useEffect, useRef, useState } from "react";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { EMPTY_DUE, dueBody, dueProblem } from "../calendar/dueDraft";
import { recordDetermination } from "./api";
import { hearingDate } from "./hearingTime";
import { EMPTY_PINPOINT, pinpointBody, pinpointEmpty } from "./pinpoint";
import { ResultTermFields, type TermDraft } from "./ResultTermFields";
import {
  HEARING_STATUS_OPTIONS,
  REQUEST_DISPOSITION_OPTIONS,
  SOURCE_QUALITY_OPTIONS,
  labelFor,
  type ApplicationDetail,
  type SourceQuality,
} from "./types";

interface Props {
  code: string;
  application: ApplicationDetail;
  open: boolean;
  onClose: () => void;
  parties: ProceedingParty[];
  onRecorded?: (updated: ApplicationDetail) => void;
}

export function RecordResultModal({ code, application, open, onClose, parties, onRecorded }: Props) {
  const queryClient = useQueryClient();
  const [hearingId, setHearingId] = useState<number | null>(null);
  const [pronouncedOn, setPronouncedOn] = useState("");
  const [enteredOn, setEnteredOn] = useState("");
  const [reasonsReleasedOn, setReasonsReleasedOn] = useState("");
  const [sourceQuality, setSourceQuality] = useState<SourceQuality>("provisional_note");
  const [judicialOfficer, setJudicialOfficer] = useState("");
  const [costsTreatment, setCostsTreatment] = useState("");
  const [summary, setSummary] = useState("");
  const [dispositions, setDispositions] = useState<Record<number, string>>({});
  const [terms, setTerms] = useState<TermDraft[]>([]);
  const [nextTermKey, setNextTermKey] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Reset the form when the modal opens, not whenever the application refetches while it is open
  // (that would wipe what the user has typed).
  const appRef = useRef(application);
  appRef.current = application;
  useEffect(() => {
    if (!open) return;
    const application = appRef.current;
    const latestHearing = application.hearings[application.hearings.length - 1] ?? null;
    setHearingId(latestHearing?.id ?? null);
    setPronouncedOn("");
    setEnteredOn("");
    setReasonsReleasedOn("");
    setSourceQuality("provisional_note");
    setJudicialOfficer(latestHearing?.judicial_officer ?? "");
    setCostsTreatment("");
    setSummary("");
    const initDisp: Record<number, string> = {};
    for (const r of application.requests) {
      initDisp[r.id] = r.disposition || "pending";
    }
    setDispositions(initDisp);
    setTerms([]);
    setNextTermKey(1);
    setError(null);
  }, [open]);

  const hearingOptions = application.hearings.map((h, idx) => ({
    value: h.id,
    label: `#${h.sequence_number ?? h.occurrence_number ?? idx + 1} · ${hearingDate(h.scheduled_for) || "Unscheduled"} (${labelFor(HEARING_STATUS_OPTIONS, h.status, h.status_label)})`,
  }));

  const requestOptions = application.requests.map((r, idx) => ({
    value: r.id,
    label: `Req ${idx + 1}: ${r.summary}`,
  }));

  function addTerm() {
    const num = String(terms.length + 1);
    setTerms((prev) => [
      ...prev,
      {
        key: nextTermKey,
        term_number: num,
        kind: "operative_term",
        exact_text: "",
        request_id: null,
        party_bound_id: null,
        summary: "",
        due: EMPTY_DUE,
        notes: "",
        pinpoint: EMPTY_PINPOINT,
      },
    ]);
    setNextTermKey((k) => k + 1);
  }

  function updateTerm(key: number, patch: Partial<TermDraft>) {
    setTerms((prev) => prev.map((t) => (t.key === key ? { ...t, ...patch } : t)));
  }

  function removeTerm(key: number) {
    setTerms((prev) => prev.filter((t) => t.key !== key));
  }

  async function handleSubmit() {
    const late = terms.find((t) => t.exact_text.trim() && dueProblem(t.due));
    if (late) {
      setError(`Term ${late.term_number}: ${dueProblem(late.due)}`);
      return;
    }
    setError(null);
    setBusy(true);
    try {
      const requestDispositions = application.requests.map((r) => ({
        request_id: r.id,
        disposition: dispositions[r.id] ?? r.disposition ?? "pending",
      }));
      const cleanTerms = terms
        .filter((t) => t.exact_text.trim().length > 0)
        .map((t, idx) => {
          const parsedNum = Number(t.term_number);
          return {
            request_id: t.request_id,
            term_number: Number.isFinite(parsedNum) && parsedNum > 0 ? parsedNum : idx + 1,
            kind: t.kind,
            exact_text: t.exact_text.trim(),
            party_bound_id: t.party_bound_id,
            summary: t.summary.trim(),
            ...dueBody(t.due),
            notes: t.notes.trim() || undefined,
            ...(pinpointEmpty(t.pinpoint) ? {} : pinpointBody(t.pinpoint)),
          };
        });

      const res = await recordDetermination(code, application.id, {
        hearing_id: hearingId,
        pronounced_on: pronouncedOn.trim() || null,
        entered_on: enteredOn.trim() || null,
        reasons_released_on: reasonsReleasedOn.trim() || null,
        judicial_officer: judicialOfficer.trim() || undefined,
        source_quality: sourceQuality,
        costs_treatment: costsTreatment.trim() || undefined,
        summary: summary.trim() || undefined,
        request_dispositions: requestDispositions.length > 0 ? requestDispositions : undefined,
        terms: cleanTerms.length > 0 ? cleanTerms : undefined,
      });

      await queryClient.invalidateQueries({ queryKey: ["applications", code] });
      await queryClient.invalidateQueries({ queryKey: ["application", code, application.id] });
      await queryClient.invalidateQueries({ queryKey: ["order-requirements", code] });
      onRecorded?.(res.application);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not record result.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={open}
      title="Record result / determination"
      okText="Save result"
      confirmLoading={busy}
      onOk={handleSubmit}
      onCancel={onClose}
      width={720}
      destroyOnHidden
    >
      <div className="apps-modal-stack">
        {error && <Alert type="error" title={error} showIcon />}

        <div className="apps-form-grid">
          <div className="apps-field">
            <label className="apps-field-label">Hearing occurrence</label>
            <Select aria-label="Hearing occurrence"
              allowClear
              placeholder="Select hearing (optional)…"
              value={hearingId ?? undefined}
              onChange={(v) => setHearingId(v ?? null)}
              options={hearingOptions}
            />
          </div>

          <div className="apps-field">
            <label className="apps-field-label">Source quality</label>
            <Select aria-label="Source quality"
              value={sourceQuality}
              onChange={(v) => setSourceQuality(v)}
              options={SOURCE_QUALITY_OPTIONS}
            />
          </div>
        </div>

        <div className="apps-form-grid">
          <div className="apps-field">
            <label className="apps-field-label" htmlFor="res-pronounced">
              Pronounced date
            </label>
            <Input
              id="res-pronounced"
              type="date"
              value={pronouncedOn}
              onChange={(e) => setPronouncedOn(e.target.value)}
            />
          </div>

          <div className="apps-field">
            <label className="apps-field-label" htmlFor="res-entered">
              Entered date (optional)
            </label>
            <Input
              id="res-entered"
              type="date"
              value={enteredOn}
              onChange={(e) => setEnteredOn(e.target.value)}
            />
          </div>

          <div className="apps-field">
            <label className="apps-field-label" htmlFor="res-reasons">
              Reasons released (optional)
            </label>
            <Input
              id="res-reasons"
              type="date"
              value={reasonsReleasedOn}
              onChange={(e) => setReasonsReleasedOn(e.target.value)}
            />
          </div>
        </div>

        <div className="apps-form-grid">
          <div className="apps-field">
            <label className="apps-field-label" htmlFor="res-judge">
              Judicial officer
            </label>
            <Input
              id="res-judge"
              placeholder="Judge’s name and title"
              value={judicialOfficer}
              onChange={(e) => setJudicialOfficer(e.target.value)}
            />
          </div>

          <div className="apps-field">
            <label className="apps-field-label" htmlFor="res-costs">
              Costs treatment
            </label>
            <Input
              id="res-costs"
              placeholder="Costs as ordered"
              value={costsTreatment}
              onChange={(e) => setCostsTreatment(e.target.value)}
            />
          </div>
        </div>

        <div className="apps-field">
          <label className="apps-field-label" htmlFor="res-summary">
            Summary
          </label>
          <Input.TextArea
            id="res-summary"
            rows={2}
            placeholder="Brief outcome summary…"
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
          />
        </div>

        {application.requests.length > 0 && (
          <>
            <div className="apps-modal-section-head">
              <span>Request dispositions</span>
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {application.requests.map((r, idx) => (
                <div
                  key={r.id}
                  style={{
                    display: "grid",
                    gridTemplateColumns: "minmax(0, 1fr) 170px",
                    gap: 8,
                    alignItems: "center",
                  }}
                >
                  <span style={{ fontSize: 13 }}>
                    <strong className="num">#{idx + 1}</strong> {r.summary}
                  </span>
                  <Select aria-label="Result of this request"
                    size="small"
                    value={dispositions[r.id] ?? r.disposition ?? "pending"}
                    onChange={(v) => setDispositions((prev) => ({ ...prev, [r.id]: v }))}
                    options={REQUEST_DISPOSITION_OPTIONS}
                  />
                </div>
              ))}
            </div>
          </>
        )}

        <div className="apps-modal-section-head">
          <span>Operative order terms &amp; findings ({terms.length})</span>
          <Button size="small" icon={<PlusOutlined />} onClick={addTerm}>
            Add term
          </Button>
        </div>

        {terms.length === 0 ? (
          <div style={{ fontSize: 12, color: "var(--c-text-3)" }}>
            Add operative order terms, directions, costs orders, or findings to track compliance and create follow-up tasks.
          </div>
        ) : (
          <div className="apps-term-list">
            {terms.map((t) => (
              <ResultTermFields key={t.key} code={code} term={t} parties={parties} requestOptions={requestOptions}
                onChange={(patch) => updateTerm(t.key, patch)} onRemove={() => removeTerm(t.key)} />
            ))}
          </div>
        )}
      </div>
    </Modal>
  );
}
