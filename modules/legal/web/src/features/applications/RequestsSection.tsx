import { Button, Input } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { PanelSection, StatusChip } from "@caseorg/ui/shell/parts";
import { useMenuKit } from "../claims/menuKit";
import { createApplicationRequest } from "./api";
import { requestMenu } from "./applicationMenus";
import { AddToggle, dispositionTone, SectionError, useRefresh } from "./applicationParts";
import { REQUEST_DISPOSITION_OPTIONS, labelFor, type ApplicationDetail } from "./types";

/** The orders asked for, each with what the court decided, and a form to add one. */
export function RequestsSection({ code, application, onPosition }: {
  code: string;
  application: ApplicationDetail;
  /** Open the form for a respondent's position on this request. */
  onPosition: (requestId: number) => void;
}) {
  const navigate = useNavigate();
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();
  const refresh = useRefresh(code, application.id);
  const [error, setError] = useState<string | null>(null);
  const [showAddRequest, setShowAddRequest] = useState(false);
  const [reqSummary, setReqSummary] = useState("");
  const [reqExactText, setReqExactText] = useState("");
  const [reqFactualBasis, setReqFactualBasis] = useState("");
  const [reqLegalBasis, setReqLegalBasis] = useState("");
  const [reqDraftTerms, setReqDraftTerms] = useState("");
  const [reqBusy, setReqBusy] = useState(false);

  async function handleAddRequest() {
    if (!reqSummary.trim()) {
      setError("Enter a short summary for the relief request.");
      return;
    }
    setError(null);
    setReqBusy(true);
    try {
      await createApplicationRequest(code, application.id, {
        summary: reqSummary.trim(),
        exact_text: reqExactText.trim() || undefined,
        factual_basis: reqFactualBasis.trim() || undefined,
        legal_basis: reqLegalBasis.trim() || undefined,
        draft_order_terms: reqDraftTerms.trim() || undefined,
      });
      setReqSummary("");
      setReqExactText("");
      setReqFactualBasis("");
      setReqLegalBasis("");
      setReqDraftTerms("");
      setShowAddRequest(false);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add request.");
    } finally {
      setReqBusy(false);
    }
  }

  return (
    <PanelSection title="Asked for, and the result" count={application.requests.length} extra={
      <AddToggle open={showAddRequest} name="Add request" onClick={() => setShowAddRequest((v) => !v)} />
    }>
      <SectionError error={error} onClose={() => setError(null)} />
      {showAddRequest && (
        <div className="apps-inline-form">
          <div className="apps-field">
            <label className="apps-field-label">Summary</label>
            <Input aria-label="Summary"
              size="small"
              placeholder="Short description of relief sought…"
              value={reqSummary}
              onChange={(e) => setReqSummary(e.target.value)}
            />
          </div>
          <div className="apps-field">
            <label className="apps-field-label">Exact order text sought</label>
            <Input.TextArea aria-label="Exact order text sought"
              size="small"
              rows={2}
              placeholder="Verbatim wording from Part 1 of the Notice of Application…"
              value={reqExactText}
              onChange={(e) => setReqExactText(e.target.value)}
            />
          </div>
          <div className="apps-form-grid">
            <div className="apps-field">
              <label className="apps-field-label">Factual basis (Part 2)</label>
              <Input.TextArea aria-label="Factual basis (Part 2)"
                size="small"
                rows={2}
                placeholder="Key facts relied upon…"
                value={reqFactualBasis}
                onChange={(e) => setReqFactualBasis(e.target.value)}
              />
            </div>
            <div className="apps-field">
              <label className="apps-field-label">Legal basis (Part 3)</label>
              <Input.TextArea aria-label="Legal basis (Part 3)"
                size="small"
                rows={2}
                placeholder="Rules, statutes, and authorities…"
                value={reqLegalBasis}
                onChange={(e) => setReqLegalBasis(e.target.value)}
              />
            </div>
          </div>
          <div className="apps-field">
            <label className="apps-field-label">Draft order terms (optional)</label>
            <Input aria-label="Draft order terms (optional)"
              size="small"
              placeholder="Proposed operative wording…"
              value={reqDraftTerms}
              onChange={(e) => setReqDraftTerms(e.target.value)}
            />
          </div>
          <div className="apps-form-actions">
            <Button size="small" onClick={() => setShowAddRequest(false)}>
              Cancel
            </Button>
            <Button size="small" type="primary" loading={reqBusy} onClick={handleAddRequest}>
              Save request
            </Button>
          </div>
        </div>
      )}
      {application.requests.length === 0 && !showAddRequest && <p className="muted">No orders asked for are recorded yet.</p>}
      <ol className="apps-list">
        {application.requests.map((req, i) => (
          <li key={req.id} className="apps-numbered" {...rowMenu.bind(() => requestMenu(kit, code, navigate, req, () => onPosition(req.id)))}>
            <span className="num muted">{i + 1}</span>
            <div className="cell2">
              <span className="cell2-plain">{req.summary}</span>
              <span>
                <StatusChip tone={dispositionTone(req.disposition)}>
                  {labelFor(REQUEST_DISPOSITION_OPTIONS, req.disposition, req.disposition_label)}
                </StatusChip>
              </span>
              {(req.exact_text || req.factual_basis || req.legal_basis) && (
                <details>
                  <summary>Wording and basis</summary>
                  {req.exact_text && <blockquote className="apps-quote">{req.exact_text}</blockquote>}
                  {req.factual_basis && <p className="apps-block-text"><strong>Factual basis:</strong> {req.factual_basis}</p>}
                  {req.legal_basis && <p className="apps-block-text"><strong>Legal basis:</strong> {req.legal_basis}</p>}
                </details>
              )}
            </div>
          </li>
        ))}
      </ol>
      {rowMenu.menu}
    </PanelSection>
  );
}
