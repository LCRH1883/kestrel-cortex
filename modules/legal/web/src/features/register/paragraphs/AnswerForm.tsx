import { CheckOutlined } from "@caseorg/ui/icons";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { PartySelect } from "@caseorg/ui/parties/PartySelect";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Select } from "antd";
import { useState } from "react";
import { matchResponseToParagraphs } from "../api";
import { BASIS_KINDS, STANCES } from "./answerOptions";

/** Record what a party answered to the ticked paragraphs. */
export function AnswerForm({ code, familyId, versionId, parties, selectedIds, onDone }: {
  code: string;
  familyId: number;
  versionId: number;
  parties: ProceedingParty[];
  selectedIds: number[];
  /** The answer is recorded on the ticked paragraphs. */
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const { message } = AntApp.useApp();
  const [respPartyId, setRespPartyId] = useState<number | null>(defaultResponder(parties));
  const [stance, setStance] = useState("denies");
  const [basisKind, setBasisKind] = useState("express");
  const [ruleRef, setRuleRef] = useState("");
  const [qualText, setQualText] = useState("");
  const [respSummary, setRespSummary] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleMatchResponse() {
    if (!selectedIds.length || !respPartyId) {
      setError("Select target paragraphs and a responding party.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await matchResponseToParagraphs(code, {
        source_paragraph_ids: selectedIds,
        responding_party_id: respPartyId,
        stance,
        basis_kind: basisKind,
        rule_reference: ruleRef.trim(),
        qualification_text: qualText.trim(),
        summary: respSummary.trim(),
      });
      setRespSummary("");
      setQualText("");
      message.success(`Recorded the answer on ${selectedIds.length} paragraph${selectedIds.length === 1 ? "" : "s"}.`);
      onDone();
      queryClient.invalidateQueries({ queryKey: ["register-paragraphs", code, familyId, versionId] });
      queryClient.invalidateQueries({ queryKey: ["claims", code] });
      void queryClient.invalidateQueries({ queryKey: ["register", code] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="reg-form-grid para-form">
      {error && <Alert type="error" showIcon title={error} />}
      <p className="muted" title="Several paragraphs can share one answer, such as 'denies ¶ 4–12'. The basis keeps what a party said apart from what a rule presumes.">
        {selectedIds.length
          ? `One answer for ${selectedIds.length} ticked paragraph${selectedIds.length === 1 ? "" : "s"}.`
          : "Tick the paragraphs this answers."}
      </p>
      <div className="reg-form-row2">
        <div className="reg-field">
          <span className="reg-field-label">Responding party</span>
          <PartySelect
            label="Responding party"
            allowClear={false}
            parties={parties}
            value={respPartyId}
            onChange={setRespPartyId}
          />
        </div>
        <div className="reg-field">
          <span className="reg-field-label">Position</span>
          <Select aria-label="Position" value={stance} onChange={setStance} options={STANCES} />
        </div>
      </div>
      <div className="reg-form-row2">
        <div className="reg-field">
          <span className="reg-field-label">Basis (express vs rule-based)</span>
          <Select aria-label="Basis" value={basisKind} onChange={setBasisKind} options={BASIS_KINDS} />
        </div>
        <div className="reg-field">
          <span className="reg-field-label">Rule reference (optional)</span>
          <Input aria-label="Rule reference (optional)" value={ruleRef} onChange={(e) => setRuleRef(e.target.value)} placeholder="e.g. Rule 3-3(8)" />
        </div>
      </div>
      <Input
        value={qualText}
        onChange={(e) => setQualText(e.target.value)}
        aria-label="Qualification"
        placeholder="Qualification / partial admission wording (optional)"
      />
      <Input.TextArea
        autoSize={{ minRows: 2, maxRows: 3 }}
        value={respSummary}
        onChange={(e) => setRespSummary(e.target.value)}
        aria-label="Summary"
        placeholder="Summary, also shown on the linked claims"
      />
      <Button
        type="primary"
        icon={<CheckOutlined />}
        disabled={!selectedIds.length || !respPartyId}
        loading={busy}
        onClick={handleMatchResponse}
      >
        Record answer for {selectedIds.length} paragraph{selectedIds.length === 1 ? "" : "s"}
      </Button>
    </div>
  );
}

/** Who usually answers: the first defendant or respondent. */
export function defaultResponder(parties: ProceedingParty[]): number | null {
  return parties.find((p) => p.role === "defendant" || p.role === "respondent")?.id ?? parties[0]?.id ?? null;
}
