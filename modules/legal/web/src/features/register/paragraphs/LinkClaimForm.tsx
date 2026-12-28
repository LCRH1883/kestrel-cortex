import { LinkOutlined } from "@caseorg/ui/icons";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import {
  allegationReady, emptyAllegation, ensureParty, NewAllegationFields, titleFromText, type NewAllegationValue,
} from "@caseorg/viewers/pdf/NewAllegation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Radio, Select } from "antd";
import { useState } from "react";
import { linkParagraphsToClaim } from "../api";
import type { RegisterFamilyDetail, RegisterParagraphRow } from "../types";
import { allegationWords } from "./paragraphText";

export type ClaimMode = "each" | "one" | "existing";

/** Make allegations from the ticked paragraphs, or add them to one the case already has. */
export function LinkClaimForm({ code, family, versionId, paragraphs, selectedIds, claimMode, setClaimMode, onDone }: {
  code: string;
  family: RegisterFamilyDetail;
  versionId: number;
  paragraphs: RegisterParagraphRow[];
  selectedIds: number[];
  claimMode: ClaimMode;
  setClaimMode: (mode: ClaimMode) => void;
  /** The ticked paragraphs are linked. */
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const { message } = AntApp.useApp();
  const [claimLocalId, setClaimLocalId] = useState("");
  const [draft, setDraft] = useState<NewAllegationValue>(emptyAllegation("", family.party?.id ?? null));
  const [claimRole, setClaimRole] = useState("material_fact");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const claimsQuery = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
  });

  const firstSelected = paragraphs.find((p) => p.id === selectedIds[0]);
  const defaultClaimTitle = firstSelected ? titleFromText(allegationWords(firstSelected)) : "";
  const linkReady =
    selectedIds.length > 0 &&
    (claimMode === "existing" ? !!claimLocalId : allegationReady(draft, false));

  async function handleLinkClaim() {
    if (!selectedIds.length) {
      setError("Tick one or more paragraphs first.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      const chosen = paragraphs.filter((p) => selectedIds.includes(p.id));
      if (chosen.length !== selectedIds.length || chosen.some((p) => !allegationWords(p))) {
        setError("Choose paragraphs with current wording. Leave out headings and removed paragraphs.");
        return;
      }
      if (claimMode === "existing") {
        await linkParagraphsToClaim(code, { paragraph_ids: selectedIds, claim_local_id: claimLocalId, role: claimRole });
        message.success(`Linked ${chosen.length} paragraph${chosen.length === 1 ? "" : "s"} to ${claimLocalId}.`);
      } else {
        const partyId = await ensureParty(code, draft);
        if (draft.partyId == null) setDraft({ ...draft, partyId });
        const groups =
          claimMode === "each"
            ? chosen.map((p) => ({ ids: [p.id], title: titleFromText(allegationWords(p)) || `¶ ${p.label}` }))
            : [{ ids: chosen.map((p) => p.id), title: draft.title.trim() || defaultClaimTitle }];
        const made: string[] = [];
        for (const g of groups) {
          const res = await linkParagraphsToClaim(code, {
            paragraph_ids: g.ids,
            new_claim_title: g.title,
            advanced_by_id: partyId,
            role: claimRole,
          });
          made.push(res.claim.local_id);
        }
        message.success(
          made.length === 1
            ? `Created allegation ${made[0]}.`
            : `Created ${made.length} allegations (${made[0]}–${made[made.length - 1]}).`,
        );
        setDraft({ ...draft, title: "" });
      }
      onDone();
      queryClient.invalidateQueries({ queryKey: ["proceedings"] });
      queryClient.invalidateQueries({ queryKey: ["register-paragraphs", code, family.id, versionId] });
      queryClient.invalidateQueries({ queryKey: ["claims", code] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="reg-form-grid para-form">
      {error && <Alert type="error" showIcon title={error} />}
      {selectedIds.length === 0 && (
        <Alert
          type="info"
          showIcon
          title="Tick paragraphs in the list first"
          description="Then create allegations from them, or add them to an allegation you already have."
        />
      )}
      <Radio.Group aria-label="Make allegations" className="para-choices" value={claimMode}
        onChange={(e) => setClaimMode(e.target.value)}
        options={[
          { value: "each", label: "New allegation for each" },
          { value: "one", label: "One new allegation" },
          { value: "existing", label: "Existing allegation" },
        ]} />
      {claimMode === "existing" ? (
        <Select aria-label="Existing allegation"
          showSearch
          value={claimLocalId || undefined}
          onChange={setClaimLocalId}
          optionFilterProp="label"
          placeholder={claimsQuery.data?.length ? "Pick an allegation…" : "This case has no allegations yet"}
          options={(claimsQuery.data ?? []).map((c) => ({
            value: c.local_id,
            label: `${c.local_id} · ${c.title}`,
          }))}
        />
      ) : (
        <>
          {claimMode === "each" && (
            <span className="muted">
              Each ticked paragraph becomes its own allegation (next A-numbers), titled from its first
              sentence. You can rename them on the Claims page.
            </span>
          )}
          {claimMode === "one" && (
            <Input
              value={draft.title}
              onChange={(e) => setDraft({ ...draft, title: e.target.value })}
              placeholder={defaultClaimTitle || "Short allegation title"}
              aria-label="Allegation title"
            />
          )}
          <NewAllegationFields code={code} value={draft} onChange={setDraft} showTitle={false} />
        </>
      )}
      <Select aria-label="Role of the paragraph"
        value={claimRole}
        onChange={setClaimRole}
        options={[
          { value: "material_fact", label: "Material fact" },
          { value: "relief", label: "Relief sought" },
          { value: "legal_basis", label: "Legal basis" },
          { value: "response", label: "Response / position" },
          { value: "background", label: "Background" },
        ]}
      />
      <Button
        type="primary"
        icon={<LinkOutlined />}
        disabled={!linkReady}
        loading={busy}
        onClick={handleLinkClaim}
      >
        {claimMode === "each"
          ? `Create ${selectedIds.length} allegation${selectedIds.length === 1 ? "" : "s"}`
          : claimMode === "one"
            ? `Create allegation from ${selectedIds.length} paragraph${selectedIds.length === 1 ? "" : "s"}`
            : `Add ${selectedIds.length} paragraph${selectedIds.length === 1 ? "" : "s"} to ${claimLocalId || "allegation"}`}
      </Button>
    </div>
  );
}
