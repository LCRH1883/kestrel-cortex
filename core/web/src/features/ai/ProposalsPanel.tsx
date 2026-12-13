import { CheckOutlined, CloseOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Segmented, Select, Space, Spin } from "antd";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, api } from "@caseorg/api-client/api";
import { ListRow, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import {
  PROPOSAL_KIND_LABELS,
  buildProposalsQueryString,
  canReviewProposal,
  formatPayloadJson,
  parseEditablePayload,
  proposalKindLabel,
  proposalStatusBadgeClass,
  proposalStatusLabel,
} from "./proposals";
import type {
  Proposal,
  ProposalAcceptResponse,
  ProposalKind,
  ProposalListResponse,
} from "./types";

type StatusFilter = "pending" | "accepted" | "rejected" | "all";

const KIND_OPTIONS: Array<{ value: ProposalKind | "all"; label: string }> = [
  { value: "all", label: "All kinds" },
  ...(Object.entries(PROPOSAL_KIND_LABELS) as Array<[ProposalKind, string]>).map(
    ([value, label]) => ({ value, label }),
  ),
];

function readerUrl(code: string, label: string, version: number, page?: number | null, anchorId?: number | null) {
  const qs = new URLSearchParams();
  qs.set("v", String(version));
  if (page) qs.set("page", String(page));
  if (anchorId) qs.set("anchor", String(anchorId));
  return `/c/${code}/read/${encodeURIComponent(label)}?${qs.toString()}`;
}

function formatShortTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function ProposalsPanel({
  code,
  runFilter,
  onClearRunFilter,
}: {
  code: string;
  runFilter?: string | null;
  onClearRunFilter?: () => void;
}) {
  const qc = useQueryClient();
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("pending");
  const [kindFilter, setKindFilter] = useState<ProposalKind | "all">("all");
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const [editTitle, setEditTitle] = useState("");
  const [editPayloadJson, setEditPayloadJson] = useState("{}");
  const [reviewNotes, setReviewNotes] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [lastCreatedNote, setLastCreatedNote] = useState<string | null>(null);

  const queryString = buildProposalsQueryString({
    status: statusFilter,
    kind: kindFilter,
    runId: runFilter,
  });

  const proposalsQuery = useQuery({
    queryKey: ["ai-proposals", code, statusFilter, kindFilter, runFilter ?? ""],
    queryFn: () => api<ProposalListResponse>(`proceedings/${code}/ai/proposals${queryString}`),
  });

  const items = proposalsQuery.data?.proposals ?? [];
  const activeProposal: Proposal | null =
    items.find((p) => p.id === selectedId) ?? items[0] ?? null;

  useEffect(() => {
    if (activeProposal) {
      setEditTitle(activeProposal.title);
      setEditPayloadJson(formatPayloadJson(activeProposal.payload));
      setReviewNotes(activeProposal.review_notes || "");
      setActionError(null);
    }
  }, [activeProposal?.id, activeProposal?.updated_at]);

  const invalidateAll = () => {
    qc.invalidateQueries({ queryKey: ["ai-proposals", code] });
    qc.invalidateQueries({ queryKey: ["ai-proposals-pending", code] });
    qc.invalidateQueries({ queryKey: ["ai-agent-runs", code] });
    qc.invalidateQueries({ queryKey: ["ai-snippets", code] });
  };

  const acceptMut = useMutation({
    mutationFn: () => {
      if (!activeProposal) throw new Error("No proposal selected");
      const parsed = parseEditablePayload(editPayloadJson);
      if (!parsed.ok) {
        throw new Error(parsed.error);
      }
      const trimmedTitle = editTitle.trim();
      if (!trimmedTitle) {
        throw new Error("Title cannot be empty.");
      }
      return api<ProposalAcceptResponse>(
        `proceedings/${code}/ai/proposals/${activeProposal.id}/accept`,
        {
          method: "POST",
          body: JSON.stringify({
            title: trimmedTitle,
            payload: parsed.value,
            review_notes: reviewNotes.trim(),
          }),
        },
      );
    },
    onSuccess: (res) => {
      setActionError(null);
      setLastCreatedNote(
        `Applied proposal #${res.proposal.id} → ${res.proposal.created_object_type} #${res.proposal.created_object_id}.`,
      );
      invalidateAll();
    },
    onError: (err) => {
      if (err instanceof ApiError) setActionError(`${err.status}: ${err.message}`);
      else if (err instanceof Error) setActionError(err.message);
      else setActionError(String(err));
    },
  });

  const rejectMut = useMutation({
    mutationFn: () => {
      if (!activeProposal) throw new Error("No proposal selected");
      return api<{ proposal: Proposal }>(
        `proceedings/${code}/ai/proposals/${activeProposal.id}/reject`,
        {
          method: "POST",
          body: JSON.stringify({ review_notes: reviewNotes.trim() }),
        },
      );
    },
    onSuccess: (res) => {
      setActionError(null);
      setLastCreatedNote(`Rejected proposal #${res.proposal.id}. No case record was modified.`);
      invalidateAll();
    },
    onError: (err) => {
      if (err instanceof ApiError) setActionError(`${err.status}: ${err.message}`);
      else if (err instanceof Error) setActionError(err.message);
      else setActionError(String(err));
    },
  });

  const editable = canReviewProposal(activeProposal);

  return (
    <div className="ai-proposals-layout">
      <div className="ai-proposals-filters">
        <Segmented
          aria-label="Proposal status"
          size="small"
          value={statusFilter}
          onChange={(v) => {
            setStatusFilter(v as StatusFilter);
            setLastCreatedNote(null);
          }}
          options={[
            {
              value: "pending",
              label:
                (proposalsQuery.data?.pending_count ?? 0) > 0
                  ? `Pending (${proposalsQuery.data?.pending_count})`
                  : "Pending",
            },
            { value: "accepted", label: "Accepted" },
            { value: "rejected", label: "Rejected" },
            { value: "all", label: "All" },
          ]}
        />
        <Select
          aria-label="Proposal kind"
          size="small"
          style={{ width: 160 }}
          value={kindFilter}
          onChange={(v) => setKindFilter(v as ProposalKind | "all")}
          options={KIND_OPTIONS}
        />
        {runFilter && (
          <span className="ai-badge ai-badge-candidate">
            Run: <span className="ai-mono" style={{ marginLeft: 4 }}>{runFilter}</span>
            {onClearRunFilter && (
              <button
                type="button"
                className="ai-inline-clear"
                aria-label="Clear run filter"
                onClick={onClearRunFilter}
              >
                ×
              </button>
            )}
          </span>
        )}
        {proposalsQuery.isFetching && <Spin size="small" />}
      </div>

      {lastCreatedNote && (
        <Alert
          type="success"
          showIcon
          closable
          onClose={() => setLastCreatedNote(null)}
          message={lastCreatedNote}
        />
      )}

      <div className="ai-proposals-body">
        <div className="ai-proposals-list">
          <PanelSection title="Proposals" count={items.length}>
            {items.map((p) => {
              const sourceMeta = [
                p.run_id ? `run ${p.run_id.slice(0, 12)}` : p.model_id || p.provider_name || "MCP",
                formatShortTime(p.created_at),
                p.citations.length > 0 ? `${p.citations.length} cite(s)` : null,
              ]
                .filter(Boolean)
                .join(" · ");
              return (
                <ListRow
                  key={p.id}
                  selected={activeProposal?.id === p.id}
                  title={p.title}
                  secondary={sourceMeta}
                  trailing={
                    <Space size={4}>
                      <span className="ai-badge">{proposalKindLabel(p.kind)}</span>
                      <span className={`ai-badge ${proposalStatusBadgeClass(p.status)}`}>
                        {proposalStatusLabel(p.status)}
                      </span>
                    </Space>
                  }
                  onClick={() => {
                    setSelectedId(p.id);
                    setActionError(null);
                  }}
                />
              );
            })}
            {!proposalsQuery.isPending && items.length === 0 && (
              <div className="muted" style={{ fontSize: 12 }}>
                No proposals match this filter. AI agents never write directly to case records — any proposed claim, argument, comment, tag, draft, or snippet appears here for review.
              </div>
            )}
          </PanelSection>
        </div>

        <div className="ai-proposals-inspector">
          {activeProposal ? (
            <>
              <div className="ai-runs-header">
                <Space wrap size={6}>
                  <strong>Proposal #{activeProposal.id}</strong>
                  <span className="ai-badge">{proposalKindLabel(activeProposal.kind)}</span>
                  <span className={`ai-badge ${proposalStatusBadgeClass(activeProposal.status)}`}>
                    {proposalStatusLabel(activeProposal.status)}
                  </span>
                </Space>
                <span className="muted" style={{ fontSize: 11 }}>
                  Created {formatShortTime(activeProposal.created_at)}
                </span>
              </div>

              <PropertyList labelWidth={96}>
                <Prop label="Proposed by">{activeProposal.created_by || "—"}</Prop>
                <Prop label="Run">
                  {activeProposal.run_id ? (
                    <span className="ai-mono">{activeProposal.run_id}</span>
                  ) : (
                    "—"
                  )}
                </Prop>
                <Prop label="Model">
                  {activeProposal.model_id || activeProposal.provider_name || "—"}
                </Prop>
                {activeProposal.reviewed_by && (
                  <Prop label="Reviewed by">
                    {activeProposal.reviewed_by} · {formatShortTime(activeProposal.reviewed_at)}
                  </Prop>
                )}
                {activeProposal.status === "accepted" && activeProposal.created_object_type && (
                  <Prop label="Created record">
                    <span className="ai-mono">
                      {activeProposal.created_object_type} #{activeProposal.created_object_id}
                    </span>
                  </Prop>
                )}
              </PropertyList>

              {activeProposal.rationale && (
                <div className="ai-proposal-section">
                  <div className="muted" style={{ fontSize: 11, marginBottom: 2 }}>
                    Agent rationale
                  </div>
                  <div className="ai-proposal-rationale">{activeProposal.rationale}</div>
                </div>
              )}

              <div className="ai-proposal-section">
                <div className="muted" style={{ fontSize: 11, marginBottom: 2 }}>
                  Title {editable ? "(editable before accepting)" : ""}
                </div>
                {editable ? (
                  <Input
                    size="small"
                    value={editTitle}
                    onChange={(e) => setEditTitle(e.target.value)}
                  />
                ) : (
                  <div style={{ fontWeight: 500 }}>{activeProposal.title}</div>
                )}
              </div>

              <div className="ai-proposal-section">
                <div className="muted" style={{ fontSize: 11, marginBottom: 2 }}>
                  Structured payload {editable ? "(JSON — editable before accepting)" : ""}
                </div>
                {editable ? (
                  <Input.TextArea
                    className="ai-proposal-json"
                    rows={8}
                    value={editPayloadJson}
                    onChange={(e) => setEditPayloadJson(e.target.value)}
                  />
                ) : (
                  <pre className="ai-proposal-json-readonly">
                    {formatPayloadJson(activeProposal.payload)}
                  </pre>
                )}
              </div>

              {activeProposal.citations.length > 0 && (
                <div className="ai-proposal-section">
                  <div className="muted" style={{ fontSize: 11, marginBottom: 4 }}>
                    Citations ({activeProposal.citations.length})
                  </div>
                  <div className="ai-cite-list">
                    {activeProposal.citations.map((c, idx) => (
                      <div key={idx} className="ai-cite-item">
                        {c.label && c.version ? (
                          <Link
                            className="ai-cite-link"
                            to={readerUrl(code, c.label, c.version, c.page, c.anchor_id)}
                          >
                            {c.label} v{c.version}
                            {c.page ? ` p.${c.page}` : ""}
                          </Link>
                        ) : (
                          <span className="ai-mono">
                            {c.label || (c.anchor_id ? `anchor #${c.anchor_id}` : "source")}
                          </span>
                        )}
                        {c.quote && <div>“{c.quote}”</div>}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="ai-proposal-section">
                <div className="muted" style={{ fontSize: 11, marginBottom: 2 }}>
                  Review notes
                </div>
                {editable ? (
                  <Input.TextArea
                    rows={2}
                    placeholder="Optional audit note recorded on accept or reject…"
                    value={reviewNotes}
                    onChange={(e) => setReviewNotes(e.target.value)}
                  />
                ) : (
                  <div className="muted">{activeProposal.review_notes || "No review notes."}</div>
                )}
              </div>

              {actionError && (
                <Alert
                  type="error"
                  showIcon
                  style={{ marginTop: 8 }}
                  message="Could not apply proposal"
                  description={actionError}
                />
              )}

              <div className="ai-form-row" style={{ marginTop: 10 }}>
                <Button
                  type="primary"
                  size="small"
                  icon={<CheckOutlined />}
                  disabled={!editable}
                  loading={acceptMut.isPending}
                  onClick={() => acceptMut.mutate()}
                >
                  Accept &amp; apply
                </Button>
                <Button
                  danger
                  size="small"
                  icon={<CloseOutlined />}
                  disabled={!editable}
                  loading={rejectMut.isPending}
                  onClick={() => rejectMut.mutate()}
                >
                  Reject
                </Button>
                {!editable && (
                  <span className="muted" style={{ fontSize: 12 }}>
                    Already {proposalStatusLabel(activeProposal.status).toLowerCase()}.
                  </span>
                )}
              </div>
            </>
          ) : (
            <div className="muted" style={{ fontSize: 12 }}>
              Select a proposal from the list to inspect its payload, citations, and apply or reject it.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
