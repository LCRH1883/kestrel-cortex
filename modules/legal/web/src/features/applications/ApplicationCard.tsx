import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import {
  CheckCircleOutlined,
  CheckSquareOutlined,
  DeleteOutlined,
  FileTextOutlined,
  PlusOutlined,
} from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Select, Tabs } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, type ProceedingParty } from "@caseorg/api-client/api";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PartySelect } from "@caseorg/ui/parties/PartySelect";
import { documentsUrl, taskUrl } from "@caseorg/ui/links/urls";
import {
  attachApplicationMaterial,
  createApplicationRequest,
  createTaskFromTerm,
  deleteApplicationMaterial,
  updateApplication,
  updateOrderTerm,
  upsertRequestPosition,
} from "./api";
import { useMenuKit } from "../claims/menuKit";
import { determinationMenu, materialMenu, requestMenu, termMenu } from "./applicationMenus";
import { HearingTab } from "./HearingTab";
import { RecordResultModal } from "./RecordResultModal";
import { Respondents } from "./Respondents";
import {
  APPLICATION_STATUS_OPTIONS,
  MATERIAL_ROLE_OPTIONS,
  MATERIAL_STATUS_OPTIONS,
  ORDER_TERM_KIND_OPTIONS,
  ORDER_TERM_STATUS_OPTIONS,
  REQUEST_DISPOSITION_OPTIONS,
  RESPONSE_STANCE_OPTIONS,
  ROUTE_OPTIONS,
  SOURCE_QUALITY_OPTIONS,
  labelFor,
  type ApplicationDetail,
  type ApplicationRequestItem,
  type MaterialFilingStatus,
  type MaterialRole,
  type ResponseStance,
} from "./types";

interface RegisterDocOption {
  id: number;
  display_label: string;
  official_title?: string;
}

interface RegisterDocsResponse {
  items: RegisterDocOption[];
}

interface Props {
  code: string;
  application: ApplicationDetail;
  parties: ProceedingParty[];
}

function dispositionPillClass(disposition: string): string {
  if (disposition === "granted") return "apps-pill apps-pill-ok";
  if (disposition === "granted_modified" || disposition === "adjourned" || disposition === "reserved") {
    return "apps-pill apps-pill-warn";
  }
  if (disposition === "refused" || disposition === "withdrawn") {
    return "apps-pill apps-pill-error";
  }
  return "apps-pill";
}

function stancePillClass(stance: string): string {
  if (stance === "consents") return "apps-pill apps-pill-ok";
  if (stance === "opposes") return "apps-pill apps-pill-error";
  if (stance === "partly") return "apps-pill apps-pill-warn";
  return "apps-pill";
}

function materialStatusPillClass(status: string): string {
  if (status === "filed" || status === "relied_on") return "apps-pill apps-pill-ok";
  if (status === "served_unfiled") return "apps-pill apps-pill-warn";
  if (status === "excluded") return "apps-pill apps-pill-error";
  return "apps-pill";
}

function partyLabel(
  party: { id?: number; name?: string } | null | undefined,
  fallbackName: string | null | undefined,
  partyId: number | null | undefined,
  parties: ProceedingParty[],
): string {
  if (party?.name) return party.name;
  if (fallbackName) return fallbackName;
  if (partyId != null) {
    const found = parties.find((p) => p.id === partyId);
    if (found) return found.name;
  }
  return "Unknown party";
}

export function ApplicationCard({ code, application, parties }: Props) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();
  const [activeTab, setActiveTab] = useState("requests");
  const [resultOpen, setResultOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [statusBusy, setStatusBusy] = useState(false);

  // Add request form state
  const [showAddRequest, setShowAddRequest] = useState(false);
  const [reqSummary, setReqSummary] = useState("");
  const [reqExactText, setReqExactText] = useState("");
  const [reqFactualBasis, setReqFactualBasis] = useState("");
  const [reqLegalBasis, setReqLegalBasis] = useState("");
  const [reqDraftTerms, setReqDraftTerms] = useState("");
  const [reqBusy, setReqBusy] = useState(false);

  // Per-request position form state
  const [posOpenFor, setPosOpenFor] = useState<number | null>(null);
  const [posRespondentId, setPosRespondentId] = useState<number | null>(null);
  const [posStance, setPosStance] = useState<ResponseStance>("opposes");
  const [posPassageRef, setPosPassageRef] = useState("");
  const [posNotes, setPosNotes] = useState("");
  const [posBusy, setPosBusy] = useState(false);

  // Attach material form state
  const [showAddMaterial, setShowAddMaterial] = useState(false);
  const [matFamilyId, setMatFamilyId] = useState<number | null>(null);
  const [matRole, setMatRole] = useState<MaterialRole>("supporting_affidavit");
  const [matStatus, setMatStatus] = useState<MaterialFilingStatus>("served_unfiled");
  const [matNotes, setMatNotes] = useState("");
  const [matBusy, setMatBusy] = useState(false);

  // Term task/status busy map
  const [termBusyId, setTermBusyId] = useState<number | null>(null);

  const docsQuery = useQuery({
    queryKey: ["register-options", code],
    queryFn: () => api<RegisterDocsResponse>(`proceedings/${encodeURIComponent(code)}/documents`),
    enabled: Boolean(code),
  });

  const docOptions = (docsQuery.data?.items ?? []).map((d) => ({
    value: d.id,
    label: d.display_label || d.official_title || `Document #${d.id}`,
  }));

  async function refresh() {
    await queryClient.invalidateQueries({ queryKey: ["application", code, application.id] });
    await queryClient.invalidateQueries({ queryKey: ["applications", code] });
  }

  async function handleStatusChange(nextStatus: string) {
    setActionError(null);
    setStatusBusy(true);
    try {
      await updateApplication(code, application.id, { status: nextStatus });
      await refresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not update status.");
    } finally {
      setStatusBusy(false);
    }
  }

  async function handleAddRequest() {
    if (!reqSummary.trim()) {
      setActionError("Enter a short summary for the relief request.");
      return;
    }
    setActionError(null);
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
      setActionError(err instanceof Error ? err.message : "Could not add request.");
    } finally {
      setReqBusy(false);
    }
  }

  function openPosition(reqId: number) {
    setPosOpenFor(reqId);
    setPosRespondentId(null);
    setPosStance("opposes");
    setPosPassageRef("");
    setPosNotes("");
  }

  async function handleSavePosition(reqId: number) {
    if (!posRespondentId) {
      setActionError("Select a respondent party.");
      return;
    }
    setActionError(null);
    setPosBusy(true);
    try {
      await upsertRequestPosition(code, application.id, reqId, {
        respondent_id: posRespondentId,
        stance: posStance,
        passage_ref: posPassageRef.trim() || undefined,
        notes: posNotes.trim() || undefined,
      });
      setPosOpenFor(null);
      setPosRespondentId(null);
      setPosStance("opposes");
      setPosPassageRef("");
      setPosNotes("");
      await refresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not save respondent position.");
    } finally {
      setPosBusy(false);
    }
  }

  async function handleAttachMaterial() {
    if (!matFamilyId) {
      setActionError("Select a court document to attach.");
      return;
    }
    setActionError(null);
    setMatBusy(true);
    try {
      await attachApplicationMaterial(code, application.id, {
        family_id: matFamilyId,
        role: matRole,
        filed_or_served: matStatus,
        notes: matNotes.trim() || undefined,
      });
      setMatFamilyId(null);
      setMatRole("supporting_affidavit");
      setMatStatus("served_unfiled");
      setMatNotes("");
      setShowAddMaterial(false);
      await refresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not attach document.");
    } finally {
      setMatBusy(false);
    }
  }

  async function handleDeleteMaterial(matId: number) {
    setActionError(null);
    try {
      await deleteApplicationMaterial(code, application.id, matId);
      await refresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not remove material.");
    }
  }

  async function handleTermStatusChange(termId: number, status: string) {
    setActionError(null);
    setTermBusyId(termId);
    try {
      await updateOrderTerm(code, application.id, termId, { status });
      await refresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not update order term.");
    } finally {
      setTermBusyId(null);
    }
  }

  async function handleCreateTask(termId: number) {
    setActionError(null);
    setTermBusyId(termId);
    try {
      await createTaskFromTerm(code, application.id, termId);
      await refresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not create task from order term.");
    } finally {
      setTermBusyId(null);
    }
  }

  const applicantDisplay =
    application.applicant || application.applicant_name || application.applicant_id
      ? partyLabel(application.applicant, application.applicant_name, application.applicant_id, parties)
      : null;

  const requestsTab = (
    <div className="apps-tab-body">
      <div className="apps-item-head">
        <span style={{ fontSize: 12, color: "var(--c-text-3)" }}>
          Orders sought, factual/legal basis, and per-respondent positions.
        </span>
        <Button
          size="small"
          type={showAddRequest ? "default" : "primary"}
          icon={<PlusOutlined />}
          onClick={() => setShowAddRequest((v) => !v)}
        >
          {showAddRequest ? "Cancel" : "Add request"}
        </Button>
      </div>

      {showAddRequest && (
        <div className="apps-inline-form">
          <div className="apps-field">
            <label className="apps-field-label">Summary</label>
            <Input
              size="small"
              placeholder="Short description of relief sought…"
              value={reqSummary}
              onChange={(e) => setReqSummary(e.target.value)}
            />
          </div>
          <div className="apps-field">
            <label className="apps-field-label">Exact order text sought</label>
            <Input.TextArea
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
              <Input.TextArea
                size="small"
                rows={2}
                placeholder="Key facts relied upon…"
                value={reqFactualBasis}
                onChange={(e) => setReqFactualBasis(e.target.value)}
              />
            </div>
            <div className="apps-field">
              <label className="apps-field-label">Legal basis (Part 3)</label>
              <Input.TextArea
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
            <Input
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

      {application.requests.length === 0 ? (
        <div className="apps-empty">No relief requests recorded yet. Add the first order sought above.</div>
      ) : (
        <div>
          {application.requests.map((req: ApplicationRequestItem, idx: number) => {
            const positions = req.positions ?? [];
            const isPosOpen = posOpenFor === req.id;
            return (
              <div
                key={req.id}
                className="apps-item"
                {...rowMenu.bind(() =>
                  requestMenu(kit, code, navigate, req, () => {
                    setActiveTab("requests");
                    openPosition(req.id);
                  }),
                )}
              >
                <div className="apps-item-head">
                  <span className="apps-item-title">
                    <span className="num muted" style={{ marginRight: 6 }}>
                      #{idx + 1}
                    </span>
                    {req.summary}
                  </span>
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <span className={dispositionPillClass(req.disposition)}>
                      {labelFor(REQUEST_DISPOSITION_OPTIONS, req.disposition, req.disposition_label)}
                    </span>
                    <Button size="small" onClick={() => (isPosOpen ? setPosOpenFor(null) : openPosition(req.id))}>
                      {isPosOpen ? "Close" : "+ Position"}
                    </Button>
                  </div>
                </div>

                {req.exact_text && <div className="apps-quote">{req.exact_text}</div>}

                {(req.factual_basis || req.legal_basis) && (
                  <div className="apps-form-grid">
                    {req.factual_basis && (
                      <div className="apps-block-text">
                        <strong>Factual basis:</strong> {req.factual_basis}
                      </div>
                    )}
                    {req.legal_basis && (
                      <div className="apps-block-text">
                        <strong>Legal basis:</strong> {req.legal_basis}
                      </div>
                    )}
                  </div>
                )}

                {positions.length > 0 && (
                  <div className="apps-positions">
                    {positions.map((pos) => (
                      <div key={pos.id} className="apps-position-row">
                        <strong>
                          {partyLabel(pos.respondent, pos.respondent_name, pos.respondent_id, parties)}
                        </strong>
                        <span className={stancePillClass(pos.stance)}>
                          {labelFor(RESPONSE_STANCE_OPTIONS, pos.stance, pos.stance_label)}
                        </span>
                        {pos.passage_ref && <span className="muted num">{pos.passage_ref}</span>}
                        {pos.notes && <span className="apps-block-text">{pos.notes}</span>}
                      </div>
                    ))}
                  </div>
                )}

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
                        <Select
                          size="small"
                          value={posStance}
                          onChange={(v) => setPosStance(v)}
                          options={RESPONSE_STANCE_OPTIONS}
                        />
                      </div>
                      <div className="apps-field">
                        <label className="apps-field-label">Passage ref (optional)</label>
                        <Input
                          size="small"
                          placeholder="Pleading, part and paragraph"
                          value={posPassageRef}
                          onChange={(e) => setPosPassageRef(e.target.value)}
                        />
                      </div>
                    </div>
                    <div className="apps-field">
                      <label className="apps-field-label">Notes (optional)</label>
                      <Input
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
              </div>
            );
          })}
        </div>
      )}
    </div>
  );

  const materialsTab = (
    <div className="apps-tab-body">
      <div className="apps-item-head">
        <span style={{ fontSize: 12, color: "var(--c-text-3)" }}>
          Notices, affidavits, responses, and drafts attached to this application (including served-before-filed).
        </span>
        <Button
          size="small"
          type={showAddMaterial ? "default" : "primary"}
          icon={<PlusOutlined />}
          onClick={() => setShowAddMaterial((v) => !v)}
        >
          {showAddMaterial ? "Cancel" : "Attach document"}
        </Button>
      </div>

      {showAddMaterial && (
        <div className="apps-inline-form">
          <div className="apps-form-grid">
            <div className="apps-field">
              <label className="apps-field-label">Court document</label>
              <Select
                size="small"
                showSearch
                optionFilterProp="label"
                placeholder="Select from case documents…"
                value={matFamilyId ?? undefined}
                onChange={(v) => setMatFamilyId(v)}
                options={docOptions}
              />
            </div>
            <div className="apps-field">
              <label className="apps-field-label">Role in application</label>
              <Select
                size="small"
                value={matRole}
                onChange={(v) => setMatRole(v)}
                options={MATERIAL_ROLE_OPTIONS}
              />
            </div>
            <div className="apps-field">
              <label className="apps-field-label">Filing / service status</label>
              <Select
                size="small"
                value={matStatus}
                onChange={(v) => setMatStatus(v)}
                options={MATERIAL_STATUS_OPTIONS}
              />
            </div>
          </div>
          <div className="apps-field">
            <label className="apps-field-label">Notes (optional)</label>
            <Input
              size="small"
              placeholder="Service and filing notes"
              value={matNotes}
              onChange={(e) => setMatNotes(e.target.value)}
            />
          </div>
          <div className="apps-form-actions">
            <Button size="small" onClick={() => setShowAddMaterial(false)}>
              Cancel
            </Button>
            <Button size="small" type="primary" loading={matBusy} onClick={handleAttachMaterial}>
              Attach document
            </Button>
          </div>
        </div>
      )}

      {application.materials.length === 0 ? (
        <div className="apps-empty">No materials attached yet.</div>
      ) : (
        <div>
          {application.materials.map((mat) => {
            const label =
              mat.family?.display_label ||
              mat.family_title ||
              mat.family_label ||
              docOptions.find((d) => d.value === mat.family_id)?.label ||
              `Document #${mat.family_id}`;
            return (
              <div
                key={mat.id}
                className="apps-item"
                {...rowMenu.bind(() => materialMenu(kit, code, navigate, mat, label, () => handleDeleteMaterial(mat.id)))}
              >
                <div className="apps-item-head">
                  <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
                    <FileTextOutlined style={{ color: "var(--c-text-3)" }} />
                    <RefLink to={documentsUrl(code, mat.family_id)}>{label}</RefLink>
                    <span className="apps-pill">
                      {labelFor(MATERIAL_ROLE_OPTIONS, mat.role, mat.role_label)}
                    </span>
                    <span className={materialStatusPillClass(mat.filed_or_served)}>
                      {labelFor(MATERIAL_STATUS_OPTIONS, mat.filed_or_served, mat.filed_or_served_label)}
                    </span>
                  </div>
                  <Button
                    size="small"
                    type="text"
                    danger
                    icon={<DeleteOutlined />}
                    onClick={() => handleDeleteMaterial(mat.id)}
                  >
                    Remove
                  </Button>
                </div>
                {mat.notes && <div className="apps-block-text">{mat.notes}</div>}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );

  const resultTab = (
    <div className="apps-tab-body">
      <div className="apps-item-head">
        <span style={{ fontSize: 12, color: "var(--c-text-3)" }}>
          Pronounced vs. entered dates, source quality, operative order terms, and follow-up tasks.
        </span>
        <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setResultOpen(true)}>
          Record result
        </Button>
      </div>

      {application.determinations.length === 0 ? (
        <div className="apps-empty">
          No determination recorded yet. Click <strong>Record result</strong> once the application is heard or decided.
        </div>
      ) : (
        <div>
          {application.determinations.map((det, idx) => {
            const terms = det.terms ?? [];
            return (
              <div
                key={det.id}
                className="apps-item"
                {...rowMenu.bind(() => determinationMenu(kit, code, navigate, det, () => setResultOpen(true)))}
              >
                <div className="apps-item-head">
                  <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
                    <CheckCircleOutlined style={{ color: "var(--c-accent)" }} />
                    <strong>Determination #{idx + 1}</strong>
                    <span className="apps-pill apps-pill-accent">
                      {labelFor(SOURCE_QUALITY_OPTIONS, det.source_quality, det.source_quality_label)}
                    </span>
                    {det.judicial_officer && <span className="apps-pill">{det.judicial_officer}</span>}
                    {det.order_family_id && (
                      <RefLink to={documentsUrl(code, det.order_family_id)}>
                        {det.order_family?.display_label ?? det.order_family_title ?? `Order #${det.order_family_id}`}
                      </RefLink>
                    )}
                  </div>
                </div>

                <div className="apps-dates-bar">
                  <span className="apps-date-chip">
                    <span className="apps-date-label">Pronounced:</span>
                    <span className="num">{det.pronounced_on || "—"}</span>
                  </span>
                  <span className="apps-date-chip">
                    <span className="apps-date-label">Entered:</span>
                    <span className="num">{det.entered_on || "Not entered yet"}</span>
                  </span>
                  <span className="apps-date-chip">
                    <span className="apps-date-label">Reasons:</span>
                    <span className="num">{det.reasons_released_on || "—"}</span>
                  </span>
                </div>

                {det.costs_treatment && (
                  <div className="apps-block-text">
                    <strong>Costs:</strong> {det.costs_treatment}
                  </div>
                )}

                {det.summary && <div className="apps-block-text">{det.summary}</div>}

                {terms.length > 0 && (
                  <div className="apps-term-list">
                    {terms.map((term, tIdx) => {
                      const boundName =
                        term.party_bound || term.party_bound_name || term.party_bound_id
                          ? partyLabel(term.party_bound, term.party_bound_name, term.party_bound_id, parties)
                          : null;
                      return (
                        <div
                          key={term.id}
                          className="apps-term-row"
                          {...rowMenu.bind(() =>
                            termMenu(kit, code, navigate, term, {
                              setStatus: (st) => handleTermStatusChange(term.id, st),
                              createTask: () => handleCreateTask(term.id),
                              busy: termBusyId === term.id,
                            }),
                          )}
                        >
                          <div className="apps-item-head">
                            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 6 }}>
                              <strong className="num">Term {term.term_number ?? tIdx + 1}</strong>
                              <span className="apps-pill">
                                {labelFor(ORDER_TERM_KIND_OPTIONS, term.kind, term.kind_label)}
                              </span>
                              {boundName && <span className="apps-pill">Bound: {boundName}</span>}
                              {term.due_date && (
                                <span className="apps-pill num">Due {term.due_date}</span>
                              )}
                              {term.trigger_event && (
                                <span className="muted" style={{ fontSize: 12 }}>
                                  ({term.trigger_event})
                                </span>
                              )}
                            </div>

                            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 6 }}>
                              <Select
                                size="small"
                                style={{ width: 132 }}
                                disabled={termBusyId === term.id}
                                value={term.status}
                                onChange={(v) => handleTermStatusChange(term.id, v)}
                                options={ORDER_TERM_STATUS_OPTIONS}
                              />
                              {term.linked_task_id ? (
                                <RefLink to={taskUrl(code, term.linked_task_id)}>
                                  <CheckSquareOutlined style={{ marginRight: 4 }} />
                                  Task #{term.linked_task_id}
                                </RefLink>
                              ) : (
                                <Button
                                  size="small"
                                  icon={<CheckSquareOutlined />}
                                  loading={termBusyId === term.id}
                                  onClick={() => handleCreateTask(term.id)}
                                >
                                  Create task
                                </Button>
                              )}
                            </div>
                          </div>

                          <div className="apps-block-text" style={{ color: "var(--c-text)" }}>
                            {term.exact_text}
                          </div>
                          {term.notes && <div className="apps-block-text">{term.notes}</div>}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );

  return (
    <div className="apps-centre">
      <div className="apps-header">
        <div className="apps-header-main">
          <h2 className="apps-title">{application.title} <RecordLinks code={code} source={`application:${application.id}`} /></h2>
          <div className="apps-header-pills">
            <span className="apps-pill apps-pill-accent">
              {labelFor(ROUTE_OPTIONS, application.route, application.route_label)}
            </span>
            {application.rule_profile_date && (
              <span className="apps-pill num">Rule profile {application.rule_profile_date}</span>
            )}
            {application.brought_by_other_side && (
              <span className="apps-pill apps-pill-warn">Brought by other side</span>
            )}
            {applicantDisplay && <span>Applicant: {applicantDisplay}</span>}
            <Respondents code={code} application={application} parties={parties} />
          </div>
          {application.notes && <div className="apps-block-text">{application.notes}</div>}
        </div>

        <div className="apps-header-actions">
          <Select
            size="small"
            style={{ width: 165 }}
            loading={statusBusy}
            value={application.status}
            onChange={handleStatusChange}
            options={APPLICATION_STATUS_OPTIONS}
            aria-label="Application status"
          />
        </div>
      </div>

      {actionError && (
        <div style={{ padding: "8px 16px 0" }}>
          <Alert
            type="error"
            title={actionError}
            closable
            onClose={() => setActionError(null)}
            showIcon
          />
        </div>
      )}

      <Tabs
        className="apps-tabs"
        activeKey={activeTab}
        onChange={setActiveTab}
        items={[
          {
            key: "requests",
            label: `Requests (${application.requests.length})`,
            children: requestsTab,
          },
          {
            key: "materials",
            label: `Materials (${application.materials.length})`,
            children: materialsTab,
          },
          {
            key: "hearing",
            label: `Hearing (${application.hearings.length})`,
            children: (
              <HearingTab
                code={code}
                appId={application.id}
                hearings={application.hearings}
                onChanged={refresh}
                onError={setActionError}
              />
            ),
          },
          {
            key: "result",
            label: `Result (${application.determinations.length})`,
            children: resultTab,
          },
        ]}
      />

      {rowMenu.menu}
      <RecordResultModal
        code={code}
        application={application}
        open={resultOpen}
        onClose={() => setResultOpen(false)}
        parties={parties}
        onRecorded={() => setActiveTab("result")}
      />
    </div>
  );
}
