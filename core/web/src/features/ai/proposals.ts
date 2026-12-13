import type { Proposal, ProposalKind, ProposalStatus } from "./types";

export const PROPOSAL_KIND_LABELS: Record<ProposalKind, string> = {
  claim: "Claim / issue",
  position: "Party position",
  argument: "Argument",
  evidence_use: "Evidence use",
  comment: "Source comment",
  tag: "Evidence tag",
  draft: "Working draft",
  snippet: "AI snippet",
};

export const PROPOSAL_STATUS_LABELS: Record<ProposalStatus, string> = {
  pending: "Pending",
  accepted: "Accepted",
  rejected: "Rejected",
  expired: "Expired",
};

export function proposalKindLabel(kind: string): string {
  return PROPOSAL_KIND_LABELS[kind as ProposalKind] ?? kind;
}

export function proposalStatusLabel(status: string): string {
  return PROPOSAL_STATUS_LABELS[status as ProposalStatus] ?? status;
}

export function proposalStatusBadgeClass(status: string): string {
  switch (status) {
    case "accepted":
      return "ai-badge-approved";
    case "rejected":
      return "ai-badge-rejected";
    case "expired":
      return "ai-badge-stale";
    case "pending":
    default:
      return "ai-badge-candidate";
  }
}

export function canReviewProposal(proposal: Pick<Proposal, "status"> | null | undefined): boolean {
  return proposal?.status === "pending";
}

export function formatPayloadJson(payload: Record<string, unknown>): string {
  return JSON.stringify(payload ?? {}, null, 2);
}

export function parseEditablePayload(
  rawJson: string,
): { ok: true; value: Record<string, unknown> } | { ok: false; error: string } {
  const trimmed = rawJson.trim();
  if (!trimmed) {
    return { ok: false, error: "Payload JSON cannot be empty." };
  }
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return { ok: false, error: "Payload must be a JSON object." };
    }
    return { ok: true, value: parsed as Record<string, unknown> };
  } catch (err) {
    const detail = err instanceof Error ? err.message : String(err);
    return { ok: false, error: `Invalid JSON: ${detail}` };
  }
}

export function buildProposalsQueryString(filters: {
  status?: string;
  kind?: string;
  runId?: string | null;
}): string {
  const qs = new URLSearchParams();
  if (filters.status) qs.set("status", filters.status);
  if (filters.kind && filters.kind !== "all") qs.set("kind", filters.kind);
  if (filters.runId && filters.runId.trim()) qs.set("run_id", filters.runId.trim());
  const text = qs.toString();
  return text ? `?${text}` : "";
}
