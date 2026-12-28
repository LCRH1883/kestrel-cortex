import { Button, Input, Select } from "antd";
import { useEffect, useState } from "react";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { PartySelect } from "@caseorg/ui/parties/PartySelect";
import { PanelSection, StatusChip } from "@caseorg/ui/shell/parts";
import { upsertRequestPosition } from "./api";
import { AddToggle, partyLabel, SectionError, stanceTone, useRefresh } from "./applicationParts";
import { RESPONSE_STANCE_OPTIONS, labelFor, type ApplicationDetail, type ResponseStance } from "./types";

/** The Positions tab: what each respondent says about each order asked for. */
export function PositionsPanel({ code, application, parties, openFor: posOpenFor, setOpenFor: setPosOpenFor }: {
  code: string;
  application: ApplicationDetail;
  parties: ProceedingParty[];
  /** The request whose form is open. */
  openFor: number | null;
  setOpenFor: (requestId: number | null) => void;
}) {
  const refresh = useRefresh(code, application.id);
  const [error, setError] = useState<string | null>(null);
  const [posRespondentId, setPosRespondentId] = useState<number | null>(null);
  const [posStance, setPosStance] = useState<ResponseStance>("opposes");
  const [posPassageRef, setPosPassageRef] = useState("");
  const [posNotes, setPosNotes] = useState("");
  const [posBusy, setPosBusy] = useState(false);

  useEffect(() => {
    setPosRespondentId(null);
    setPosStance("opposes");
    setPosPassageRef("");
    setPosNotes("");
  }, [posOpenFor]);

  async function handleSavePosition(reqId: number) {
    if (!posRespondentId) {
      setError("Select a respondent party.");
      return;
    }
    setError(null);
    setPosBusy(true);
    try {
      await upsertRequestPosition(code, application.id, reqId, {
        respondent_id: posRespondentId,
        stance: posStance,
        passage_ref: posPassageRef.trim() || undefined,
        notes: posNotes.trim() || undefined,
      });
      setPosOpenFor(null);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save respondent position.");
    } finally {
      setPosBusy(false);
    }
  }

  return (
    <div className="court-panel">
      <SectionError error={error} onClose={() => setError(null)} />
      {application.requests.length === 0 && <p className="court-note">Add an order asked for first; positions are recorded for each one.</p>}
      {application.requests.map((req, i) => {
        const positions = req.positions ?? [];
        const isPosOpen = posOpenFor === req.id;
        return (
          <PanelSection key={req.id} title={<>{i + 1}. {req.summary}</>} count={positions.length} extra={
            <AddToggle open={isPosOpen} name={`Position on request ${i + 1}`} onClick={() => setPosOpenFor(isPosOpen ? null : req.id)}>Position</AddToggle>
          }>
            {positions.length === 0 && !isPosOpen && <p className="muted">No position recorded.</p>}
            <ul className="court-lines">
              {positions.map((pos) => (
                <li key={pos.id} className="cell2">
                  <span className="cell2-plain">
                    {partyLabel(pos.respondent, pos.respondent_name, pos.respondent_id, parties)}{" "}
                    <StatusChip tone={stanceTone(pos.stance)}>{labelFor(RESPONSE_STANCE_OPTIONS, pos.stance, pos.stance_label)}</StatusChip>
                  </span>
                  {(pos.passage_ref || pos.notes) && (
                    <span className="cell2-sub">{pos.passage_ref && <span>{pos.passage_ref}</span>}{pos.notes && <span>{pos.notes}</span>}</span>
                  )}
                </li>
              ))}
            </ul>
            {isPosOpen && (
              <div className="apps-inline-form">
                <div className="apps-form-grid">
                  <div className="apps-field">
                    <label className="apps-field-label">Respondent</label>
                    <PartySelect
                      size="small"
                      label="Respondent"
                      parties={parties}
                      value={posRespondentId}
                      onChange={setPosRespondentId}
                    />
                  </div>
                  <div className="apps-field">
                    <label className="apps-field-label">Stance</label>
                    <Select aria-label="Stance"
                      size="small"
                      value={posStance}
                      onChange={(v) => setPosStance(v)}
                      options={RESPONSE_STANCE_OPTIONS}
                    />
                  </div>
                  <div className="apps-field">
                    <label className="apps-field-label">Passage ref (optional)</label>
                    <Input aria-label="Passage ref (optional)"
                      size="small"
                      placeholder="Pleading, part and paragraph"
                      value={posPassageRef}
                      onChange={(e) => setPosPassageRef(e.target.value)}
                    />
                  </div>
                </div>
                <div className="apps-field">
                  <label className="apps-field-label">Notes (optional)</label>
                  <Input aria-label="Notes (optional)"
                    size="small"
                    placeholder="Conditions or brief summary of position…"
                    value={posNotes}
                    onChange={(e) => setPosNotes(e.target.value)}
                  />
                </div>
                <div className="apps-form-actions">
                  <Button size="small" onClick={() => setPosOpenFor(null)}>
                    Cancel
                  </Button>
                  <Button
                    size="small"
                    type="primary"
                    loading={posBusy}
                    onClick={() => handleSavePosition(req.id)}
                  >
                    Save position
                  </Button>
                </div>
              </div>
            )}
          </PanelSection>
        );
      })}
    </div>
  );
}
