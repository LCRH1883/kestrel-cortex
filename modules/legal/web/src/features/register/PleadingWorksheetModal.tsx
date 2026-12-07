import {
  BulbOutlined,
  CheckOutlined,
  CloseOutlined,
  LinkOutlined,
  PlusOutlined,
  ScanOutlined,
} from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Checkbox, Input, Modal, Segmented, Select, Tabs } from "antd";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, type ClaimRow, type ProceedingParty } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import {
  allegationReady,
  emptyAllegation,
  ensureParty,
  NewAllegationFields,
  titleFromText,
  type NewAllegationValue,
} from "@caseorg/viewers/pdf/NewAllegation";
import { SourceViewer } from "@caseorg/viewers/source/SourceViewer";
import {
  addVersionParagraph,
  detectVersionParagraphs,
  linkParagraphsToClaim,
  listVersionParagraphs,
  matchResponseToParagraphs,
  suggestVersionMatches,
} from "./api";
import { useMenuKit } from "../claims/menuKit";
import { paragraphMenu } from "./registerMenus";
import type { MatchSuggestion, RegisterFamilyDetail, RegisterVersion } from "./types";

const STANCES = [
  { value: "admits", label: "Admits" },
  { value: "denies", label: "Denies" },
  { value: "partly", label: "Admits in part / qualified" },
  { value: "no_knowledge", label: "Outside knowledge" },
  { value: "consents", label: "Consents (relief)" },
  { value: "opposes", label: "Opposes (relief)" },
  { value: "no_position", label: "No position (relief)" },
];

const BASIS_KINDS = [
  { value: "express", label: "Party expressly said" },
  { value: "deemed_rule", label: "Rule-based position reviewed" },
  { value: "unreviewed", label: "Matching not reviewed" },
  { value: "not_located", label: "Response not located" },
];

interface Props {
  code: string;
  family: RegisterFamilyDetail;
  version: RegisterVersion;
  parties: ProceedingParty[];
  open: boolean;
  onClose: () => void;
}

interface SuggestionEntry {
  key: string;
  data: MatchSuggestion;
}

function stanceLabelFor(stance?: string): string {
  if (!stance) return "";
  return STANCES.find((s) => s.value === stance)?.label ?? stance;
}

export function PleadingWorksheetModal({ code, family, version, parties, open, onClose }: Props) {
  const queryClient = useQueryClient();
  const { message } = AntApp.useApp();
  const [tab, setTab] = useState("paragraphs");
  const [addOpen, setAddOpen] = useState(false);
  const [anchorId, setAnchorId] = useState<number | null>(null);
  const [detecting, setDetecting] = useState(false);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [part, setPart] = useState("Part 1");
  const [label, setLabel] = useState("");
  const [page, setPage] = useState<string>("");
  const [sourcePage, setSourcePage] = useState(1);
  const [text, setText] = useState("");
  const [claimMode, setClaimMode] = useState<"each" | "one" | "existing">("each");
  const [claimLocalId, setClaimLocalId] = useState<string>("");
  const [draft, setDraft] = useState<NewAllegationValue>(emptyAllegation("", family.party?.id ?? null));
  const [claimRole, setClaimRole] = useState("material_fact");
  const [respPartyId, setRespPartyId] = useState<number | null>(
    parties.find((p) => p.role === "defendant" || p.role === "respondent")?.id ?? parties[0]?.id ?? null,
  );
  const [stance, setStance] = useState("denies");
  const [basisKind, setBasisKind] = useState("express");
  const [ruleRef, setRuleRef] = useState("");
  const [qualText, setQualText] = useState("");
  const [respSummary, setRespSummary] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [suggestionsOpen, setSuggestionsOpen] = useState(false);
  const [suggestLoading, setSuggestLoading] = useState(false);
  const [suggestMeta, setSuggestMeta] = useState<{ versionNumber: number; extractionMethod: string } | null>(null);
  const [suggestions, setSuggestions] = useState<SuggestionEntry[]>([]);
  const [applyingKey, setApplyingKey] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      setSuggestionsOpen(false);
      setSuggestions([]);
      setSuggestMeta(null);
      setApplyingKey(null);
    }
  }, [open, version.id]);

  const paraQuery = useQuery({
    queryKey: ["register-paragraphs", code, family.id, version.id],
    queryFn: () => listVersionParagraphs(code, family.id, version.id),
    enabled: open,
  });

  const claimsQuery = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
    enabled: open,
  });

  const paragraphs = paraQuery.data?.paragraphs ?? [];

  const navigate = useNavigate();
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();
  /** Tick only this paragraph and open a tab for it (from the paragraph's context menu). */
  const onlyThen = (id: number, then: () => void) => {
    setSelectedIds([id]);
    then();
  };

  function toggle(id: number) {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  async function handleSuggestMatches() {
    setError(null);
    setSuggestLoading(true);
    try {
      const res = await suggestVersionMatches(code, family.id, version.id);
      setSuggestMeta({ versionNumber: res.version_number, extractionMethod: res.extraction_method });
      setSuggestions(
        res.suggestions.map((item, idx) => ({
          key: `${item.kind}:${item.source_paragraph_id}:${item.claim_id ?? item.claim_local_id ?? (item.target_paragraph_ids ?? []).join(",")}:${idx}`,
          data: item,
        })),
      );
      setSuggestionsOpen(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSuggestLoading(false);
    }
  }

  function handleDismissSuggestion(key: string) {
    setSuggestions((prev) => prev.filter((item) => item.key !== key));
  }

  async function handleApplySuggestion(entry: SuggestionEntry) {
    const s = entry.data;
    setError(null);
    setApplyingKey(entry.key);
    try {
      if (s.kind === "claim_link") {
        await linkParagraphsToClaim(code, {
          paragraph_ids: [s.source_paragraph_id],
          claim_local_id: s.claim_local_id || undefined,
          new_claim_title: !s.claim_local_id ? s.claim_summary || s.source_paragraph_label : undefined,
          advanced_by_id: family.party?.id ?? parties[0]?.id,
          role: "material_fact",
          note: s.reason,
        });
      } else {
        const respondingPartyId = family.party?.id ?? respPartyId ?? parties[0]?.id;
        if (!respondingPartyId) {
          throw new Error("Add or select a responding party before applying a response match.");
        }
        const hasTargets = Boolean(s.target_paragraph_ids && s.target_paragraph_ids.length > 0);
        await matchResponseToParagraphs(code, {
          source_paragraph_ids: hasTargets ? s.target_paragraph_ids : [s.source_paragraph_id],
          responding_paragraph_id: hasTargets ? s.source_paragraph_id : undefined,
          responding_party_id: respondingPartyId,
          stance: s.suggested_stance || "partly",
          basis_kind: "express",
          // The response's own words, so the allegation page shows what was pleaded in answer.
          summary: s.quoted_passage ? `${family.display_label} ${s.source_paragraph_label}: ${s.quoted_passage}` : s.reason,
        });
      }
      setSuggestions((prev) => prev.filter((item) => item.key !== entry.key));
      queryClient.invalidateQueries({ queryKey: ["register-paragraphs", code, family.id, version.id] });
      queryClient.invalidateQueries({ queryKey: ["claims", code] });
      queryClient.invalidateQueries({ queryKey: ["register", code] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setApplyingKey(null);
    }
  }

  async function handleDetect() {
    setError(null);
    setDetecting(true);
    try {
      const res = await detectVersionParagraphs(code, family.id, version.id);
      queryClient.setQueryData(["register-paragraphs", code, family.id, version.id], res);
      queryClient.invalidateQueries({ queryKey: ["register", code] });
      message.success(
        res.created
          ? `Added ${res.created} paragraph${res.created === 1 ? "" : "s"}${res.skipped ? ` (${res.skipped} already recorded)` : ""}. Check them against the PDF.`
          : `No new paragraphs: all ${res.detected} found are already recorded.`,
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setDetecting(false);
    }
  }

  // "Add as paragraph" on a PDF selection: prefill the form from the selected wording.
  function useSelection(sel: { page: number; text: string; anchorId: number | null }) {
    const m = sel.text.match(/^\s*(\d{1,3}(?:\([a-z0-9]{1,4}\))*)\s?\.\s+/i);
    if (m) setLabel(m[1]);
    setText(m ? sel.text.slice(m[0].length) : sel.text.trim());
    setPage(String(sel.page));
    setAnchorId(sel.anchorId);
    setAddOpen(true);
    setTab("paragraphs");
  }

  async function handleAddParagraph() {
    if (!label.trim()) {
      setError("Enter the printed paragraph label (e.g. ¶8 or ¶8(b)).");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await addVersionParagraph(code, family.id, version.id, {
        part: part.trim(),
        label: label.trim(),
        text,
        page: page ? Number(page) : null,
        anchor_id: anchorId,
      });
      setLabel("");
      setText("");
      setAnchorId(null);
      setAddOpen(false);
      queryClient.invalidateQueries({ queryKey: ["register-paragraphs", code, family.id, version.id] });
      queryClient.invalidateQueries({ queryKey: ["register", code] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function handleLinkClaim() {
    if (!selectedIds.length) {
      setError("Select one or more paragraphs on the right first.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      const chosen = paragraphs.filter((p) => selectedIds.includes(p.id));
      if (claimMode === "existing") {
        await linkParagraphsToClaim(code, { paragraph_ids: selectedIds, claim_local_id: claimLocalId, role: claimRole });
        message.success(`Linked ${chosen.length} paragraph${chosen.length === 1 ? "" : "s"} to ${claimLocalId}.`);
      } else {
        const partyId = await ensureParty(code, draft);
        if (draft.partyId == null) setDraft({ ...draft, partyId });
        const groups =
          claimMode === "each"
            ? chosen.map((p) => ({ ids: [p.id], title: titleFromText(p.text) || `¶ ${p.label}` }))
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
      setSelectedIds([]);
      queryClient.invalidateQueries({ queryKey: ["proceedings"] });
      queryClient.invalidateQueries({ queryKey: ["register-paragraphs", code, family.id, version.id] });
      queryClient.invalidateQueries({ queryKey: ["claims", code] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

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
      message.success(`Recorded the response on ${selectedIds.length} paragraph${selectedIds.length === 1 ? "" : "s"}.`);
      setSelectedIds([]);
      queryClient.invalidateQueries({ queryKey: ["register-paragraphs", code, family.id, version.id] });
      queryClient.invalidateQueries({ queryKey: ["claims", code] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const firstSelected = paragraphs.find((p) => p.id === selectedIds[0]);
  const defaultClaimTitle = firstSelected ? titleFromText(firstSelected.text) : "";
  const linkReady =
    selectedIds.length > 0 &&
    (claimMode === "existing" ? !!claimLocalId : allegationReady(draft, false));

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width="92vw"
      style={{ top: 24, maxWidth: 1280 }}
      title={`Pleading paragraphs & response matching — ${family.display_label} (v${version.version_number})`}
      destroyOnHidden
    >
      {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 10 }} />}
      <div className="reg-plead-toolbar">
        <div className="reg-plead-toolbar-group">
          <Button
            size="small"
            icon={<BulbOutlined />}
            loading={suggestLoading}
            onClick={handleSuggestMatches}
          >
            Suggest matches
          </Button>
          <span className="muted" style={{ fontSize: 12 }}>
            Offline local rule matcher · proposals stay unconfirmed until applied
          </span>
        </div>
        {suggestionsOpen && (
          <Button size="small" type="text" onClick={() => setSuggestionsOpen(false)}>
            Hide suggestions ({suggestions.length})
          </Button>
        )}
      </div>

      {suggestionsOpen && (
        <div className="reg-suggest-panel">
          <div className="reg-suggest-head">
            <div className="reg-suggest-title">
              <span>Suggested matches (unconfirmed · local matcher)</span>
              <span className="reg-pill">{suggestions.length} pending</span>
              {suggestMeta && (
                <span className="reg-pill reg-pill-muted mono">
                  v{suggestMeta.versionNumber} · {suggestMeta.extractionMethod}
                </span>
              )}
            </div>
            <Button
              size="small"
              type="text"
              icon={<CloseOutlined />}
              onClick={() => setSuggestionsOpen(false)}
            >
              Close
            </Button>
          </div>
          <div className="reg-suggest-note">
            Suggestions stay in preparation until explicitly applied. Review each version citation and passage before
            confirming.
          </div>
          {suggestions.length === 0 ? (
            <div style={{ padding: "10px 12px", fontSize: 12.5 }} className="muted">
              No unconfirmed local matches remaining for v{version.version_number}.
            </div>
          ) : (
            <div className="reg-suggest-list">
              {suggestions.map((entry) => {
                const s = entry.data;
                const isClaim = s.kind === "claim_link";
                const isApplying = applyingKey === entry.key;
                return (
                  <div key={entry.key} className="reg-suggest-item">
                    <div className="reg-suggest-main">
                      <div className="reg-suggest-meta">
                        <span className={`reg-pill ${isClaim ? "reg-pill-accent" : "reg-pill-purple"}`}>
                          {isClaim ? "Claim link" : "Response match"}
                        </span>
                        <span
                          className={`reg-pill ${s.confidence === "high" ? "reg-pill-ok" : "reg-pill-warn"}`}
                        >
                          {s.confidence === "high" ? "High confidence" : "Medium confidence"}
                        </span>
                        <span className="mono">
                          v{s.source_version_number} · {s.source_paragraph_label}
                        </span>
                        {s.extraction_method && (
                          <span className="muted" style={{ fontSize: 11.5 }}>
                            ({s.extraction_method})
                          </span>
                        )}
                      </div>
                      <div className="reg-suggest-target">
                        {isClaim ? (
                          <>
                            Target claim:{" "}
                            <span className="mono">{s.claim_local_id ?? "New claim"}</span>
                            {s.claim_summary ? ` — ${s.claim_summary}` : ""}
                          </>
                        ) : (
                          <>
                            Target: {s.target_family_title ?? "Pleading"}
                            {s.target_paragraph_labels && s.target_paragraph_labels.length > 0
                              ? ` (${s.target_paragraph_labels.join(", ")})`
                              : ""}
                            {s.suggested_stance ? (
                              <>
                                {" · "}
                                <span className="reg-pill">{stanceLabelFor(s.suggested_stance)}</span>
                              </>
                            ) : null}
                          </>
                        )}
                      </div>
                      {s.quoted_passage && <div className="reg-suggest-quote">“{s.quoted_passage}”</div>}
                      {s.reason && <div className="reg-suggest-reason">{s.reason}</div>}
                    </div>
                    <div className="reg-suggest-actions">
                      <Button
                        size="small"
                        type="primary"
                        icon={<CheckOutlined />}
                        loading={isApplying}
                        disabled={applyingKey !== null && !isApplying}
                        onClick={() => handleApplySuggestion(entry)}
                      >
                        Apply
                      </Button>
                      <Button
                        size="small"
                        icon={<CloseOutlined />}
                        disabled={isApplying}
                        onClick={() => handleDismissSuggestion(entry.key)}
                      >
                        Dismiss
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      <div className="reg-plead-split">
        <div className="reg-plead-col">
          {version.evidence?.label && version.evidence?.version ? (
            <SourceViewer
              code={code}
              label={version.evidence.label}
              version={version.evidence.version}
              kind={version.evidence.kind ?? "pdf"}
              page={sourcePage}
              onPageChange={setSourcePage}
              selectionAction={{ label: "Add as paragraph", icon: <PlusOutlined />, onSelect: useSelection }}
            />
          ) : (
            <div style={{ padding: 16 }} className="muted">
              No digital file is attached to this version (paper-only record). You can still record paragraphs and link
              them to claims on the right.
            </div>
          )}
        </div>

        <div className="reg-plead-col">
          <div className="reg-plead-scroll">
            <Tabs
              size="small"
              activeKey={tab}
              onChange={setTab}
              items={[
                {
                  key: "paragraphs",
                  label: `Paragraphs (${paragraphs.length})`,
                  children: (
                    <div>
                      <div className="reg-para-tools">
                        {version.evidence?.label && (
                          <Button
                            size="small"
                            type={paragraphs.length === 0 ? "primary" : "default"}
                            icon={<ScanOutlined />}
                            loading={detecting}
                            onClick={handleDetect}
                          >
                            {paragraphs.length === 0 ? "Find paragraphs in the document" : "Find missing paragraphs"}
                          </Button>
                        )}
                        <Button size="small" icon={<PlusOutlined />} onClick={() => setAddOpen(!addOpen)}>
                          Add by hand
                        </Button>
                        {selectedIds.length > 0 && (
                          <span className="reg-para-selbar">
                            <span className="num">{selectedIds.length} selected</span>
                            <Button size="small" type="link" onClick={() => setTab("link-claim")}>
                              Create allegations
                            </Button>
                            <Button size="small" type="link" onClick={() => setTab("match-response")}>
                              Match response
                            </Button>
                            <Button size="small" type="link" onClick={() => setSelectedIds([])}>
                              Clear
                            </Button>
                          </span>
                        )}
                      </div>
                      {addOpen && (
                      <div
                        style={{
                          padding: 10,
                          border: "1px solid var(--c-line-soft)",
                          borderRadius: 4,
                          marginBottom: 10,
                          background: "var(--c-panel)",
                        }}
                        className="reg-form-grid"
                      >
                        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 80px", gap: 6 }}>
                          <Input size="small" value={part} onChange={(e) => setPart(e.target.value)} placeholder="Part 1" />
                          <Input
                            size="small"
                            value={label}
                            onChange={(e) => setLabel(e.target.value)}
                            placeholder="Printed ¶ (e.g. ¶8(b))"
                          />
                          <Input size="small" value={page} onChange={(e) => setPage(e.target.value)} placeholder="Page" />
                        </div>
                        <Input.TextArea
                          size="small"
                          autoSize={{ minRows: 2, maxRows: 4 }}
                          value={text}
                          onChange={(e) => setText(e.target.value)}
                          placeholder="Paragraph text (exact printed wording)"
                        />
                        <div>
                          <Button size="small" type="primary" icon={<PlusOutlined />} loading={busy} onClick={handleAddParagraph}>
                            Add paragraph
                          </Button>
                        </div>
                      </div>
                      )}

                      {paragraphs.length === 0 ? (
                        <p className="muted">
                          No paragraphs recorded yet.{" "}
                          {version.evidence?.label
                            ? "Find them in the document, or select wording in the PDF and choose Add as paragraph."
                            : "Add them by hand."}{" "}
                          Then tick paragraphs to link them to claims or record a response.
                        </p>
                      ) : (
                        paragraphs.map((p, i) => {
                          const checked = selectedIds.includes(p.id);
                          const newPart = i === 0 || paragraphs[i - 1].part !== p.part;
                          const partIds = newPart ? paragraphs.filter((q) => q.part === p.part).map((q) => q.id) : [];
                          const allTicked = partIds.length > 0 && partIds.every((id) => selectedIds.includes(id));
                          return (
                            <div key={p.id}>
                            {newPart && (
                              <div className="reg-part-head">
                                <strong>{p.part || "No part"}</strong>
                                <span className="muted num">{partIds.length}</span>
                                <Button
                                  size="small"
                                  type="link"
                                  onClick={() =>
                                    setSelectedIds((prev) =>
                                      allTicked
                                        ? prev.filter((id) => !partIds.includes(id))
                                        : [...new Set([...prev, ...partIds])],
                                    )
                                  }
                                >
                                  {allTicked ? "Untick all" : "Tick all"}
                                </Button>
                              </div>
                            )}
                            <div
                              className={`reg-para-item${checked ? " is-selected" : ""}`}
                              {...rowMenu.bind(() =>
                                paragraphMenu(kit, code, (path) => { onClose(); navigate(path); }, family.display_label, p, {
                                  ticked: checked,
                                  toggle: () => toggle(p.id),
                                  showPage: setSourcePage,
                                  createAllegation: () =>
                                    onlyThen(p.id, () => {
                                      setClaimMode("each");
                                      setTab("link-claim");
                                    }),
                                  addToExisting: () =>
                                    onlyThen(p.id, () => {
                                      setClaimMode("existing");
                                      setTab("link-claim");
                                    }),
                                  recordResponse: () => onlyThen(p.id, () => setTab("match-response")),
                                }),
                              )}
                            >
                              <div className="reg-para-head">
                                <Checkbox checked={checked} onChange={() => toggle(p.id)}>
                                  <span className="reg-para-num" aria-label={`Paragraph ${p.label}`}>
                                    <span className="reg-para-sym" aria-hidden>
                                      ¶
                                    </span>
                                    {p.label}
                                  </span>
                                </Checkbox>
                                {p.page ? (
                                  <Button
                                    size="small"
                                    type="link"
                                    style={{ padding: 0, height: "auto" }}
                                    onClick={() => setSourcePage(p.page!)}
                                    aria-label={`Show page ${p.page}`}
                                  >
                                    page {p.page}
                                  </Button>
                                ) : null}
                                <div className="reg-badges">
                                  {p.claims.map((c) => (
                                    <RefLink key={c.id} to={claimUrl(code, c.local_id)} title={c.title}>
                                      <span className="mono">{c.local_id}</span> ({c.role_label})
                                    </RefLink>
                                  ))}
                                </div>
                              </div>
                              {p.text && <div className="reg-para-text">{p.text}</div>}
                              {p.responses.length > 0 && (
                                <div style={{ marginTop: 6, display: "grid", gap: 3 }}>
                                  {p.responses.map((r) => (
                                    <div key={r.id} style={{ fontSize: 12 }}>
                                      <span className="reg-pill">
                                        {r.responding_party}: <strong>{r.stance_label}</strong> ({r.basis_kind_label}
                                        {r.rule_reference ? ` · ${r.rule_reference}` : ""})
                                      </span>
                                      {r.summary && <span className="muted"> — {r.summary}</span>}
                                    </div>
                                  ))}
                                </div>
                              )}
                            </div>
                            </div>
                          );
                        })
                      )}
                    </div>
                  ),
                },
                {
                  key: "link-claim",
                  label: `Allegations (${selectedIds.length} ticked)`,
                  children: (
                    <div className="reg-form-grid">
                      {selectedIds.length === 0 && (
                        <Alert
                          type="info"
                          showIcon
                          title="Tick paragraphs in the Paragraphs tab first"
                          description="Then create allegations from them, or add them to an allegation you already have."
                        />
                      )}
                      <Segmented
                        block
                        size="small"
                        value={claimMode}
                        onChange={(v) => setClaimMode(v as "each" | "one" | "existing")}
                        options={[
                          { value: "each", label: "New allegation for each" },
                          { value: "one", label: "One new allegation" },
                          { value: "existing", label: "Existing allegation" },
                        ]}
                      />
                      {claimMode === "existing" ? (
                        <Select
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
                            <span className="muted" style={{ fontSize: 12 }}>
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
                      <Select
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
                  ),
                },
                {
                  key: "match-response",
                  label: `Response (${selectedIds.length} ticked)`,
                  children: (
                    <div className="reg-form-grid">
                      <Alert
                        type="info"
                        showIcon
                        title={`Apply response across ${selectedIds.length} selected paragraph(s)`}
                        description="Supports multi-paragraph range expansion (e.g. 'denies ¶4–¶12') and distinguishes express admissions/denials from rule-based deemed positions."
                      />
                      <div className="reg-form-row2">
                        <div className="reg-field">
                          <span className="reg-field-label">Responding party</span>
                          <Select
                            value={respPartyId ?? undefined}
                            onChange={setRespPartyId}
                            options={parties.map((p) => ({ value: p.id, label: `${p.name} (${p.role_label})` }))}
                          />
                        </div>
                        <div className="reg-field">
                          <span className="reg-field-label">Position</span>
                          <Select value={stance} onChange={setStance} options={STANCES} />
                        </div>
                      </div>
                      <div className="reg-form-row2">
                        <div className="reg-field">
                          <span className="reg-field-label">Basis (express vs rule-based)</span>
                          <Select value={basisKind} onChange={setBasisKind} options={BASIS_KINDS} />
                        </div>
                        <div className="reg-field">
                          <span className="reg-field-label">Rule reference (optional)</span>
                          <Input value={ruleRef} onChange={(e) => setRuleRef(e.target.value)} placeholder="e.g. Rule 3-3(8)" />
                        </div>
                      </div>
                      <Input
                        value={qualText}
                        onChange={(e) => setQualText(e.target.value)}
                        placeholder="Qualification / partial admission wording (optional)"
                      />
                      <Input.TextArea
                        autoSize={{ minRows: 2, maxRows: 3 }}
                        value={respSummary}
                        onChange={(e) => setRespSummary(e.target.value)}
                        placeholder="Summary synced to linked Claim Positions"
                      />
                      <Button
                        type="primary"
                        icon={<CheckOutlined />}
                        disabled={!selectedIds.length || !respPartyId}
                        loading={busy}
                        onClick={handleMatchResponse}
                      >
                        Record response for {selectedIds.length} paragraph(s)
                      </Button>
                    </div>
                  ),
                },
              ]}
            />
          </div>
        </div>
      </div>
      {rowMenu.menu}
    </Modal>
  );
}
