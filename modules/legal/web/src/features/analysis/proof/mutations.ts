// Write calls and picker data for the proof map's inspector and forms.
// Endpoints: server/analysis/api_proof.py (inferences, premise groups, premises, reasoning sources, challenges) and
// server/authorities/api.py (pinpoint uses with `inference_id`). Ids in request bodies are database ids, except an
// inference, which the URL and `target` name by its local id ("I1").

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, csrfHeader, type ClaimRow, type ProceedingParty } from "@caseorg/api-client/api";
import type { ArgumentRow } from "../../claims/legalApi";
import type { EvidenceUse } from "@caseorg/viewers/pdf/types";
import { matrixQuery } from "../api";
import type { GroupKind, InferencePayload, ProofFlag } from "./types";

// ---------------------------------------------------------------- request shapes

export type PremiseKind = "prop" | "use" | "inference";
export type ConclusionKind = "prop" | "element" | "claim";
export type ChallengeKind = "contrary_premise" | "competing_cause" | "credibility" | "rebuttal" | "undercutting";
export type ChallengerKind = "argument" | "prop" | "use" | "inference";
export type SourceDirection = "supports" | "challenges" | "qualifies";

export interface PremiseIn {
  kind: PremiseKind;
  id: number;
  note?: string;
}
export interface GroupIn {
  label: string;
  kind: GroupKind;
  premises: PremiseIn[];
}
export interface SourceIn {
  evidence_use_id?: number;
  anchor_id?: number;
  direction: SourceDirection;
  explanation: string;
}
export interface InferenceIn {
  conclusion: { kind: ConclusionKind; id: number };
  argument_id?: number | null;
  reasoning: string;
  proponent_id?: number | null;
  groups: GroupIn[];
  sources?: SourceIn[];
}
export interface InferencePatch {
  revision: number;
  reasoning?: string;
  proponent_id?: number | null;
  review_status?: "proposed" | "reviewed" | "rejected";
  argument_id?: number | null;
  conclusion?: { kind: ConclusionKind; id: number };
}
export interface ChallengeIn {
  target: string;
  target_premise_id?: number | null;
  kind: ChallengeKind;
  by?: { kind: ChallengerKind; id: number } | null;
  reasoning: string;
  proponent_id?: number | null;
  sources?: SourceIn[];
}

/** A challenge as GET/POST/PATCH challenges return it. Not in types.ts; read defensively. */
export interface ChallengePayload {
  id: number;
  revision: number;
  kind: ChallengeKind;
  kind_label?: string;
  target: { id?: number; local_id: string; reasoning?: string } | string;
  target_premise: number | { id: number; label?: string } | null;
  by?: { kind: ChallengerKind; id: number; label?: string } | null;
  reasoning: string;
  proponent: { id: number; name: string; role?: string } | null;
  review_status: "proposed" | "reviewed" | "rejected";
  sources?: InferencePayload["sources"];
}

// ---------------------------------------------------------------- transport

const P = (code: string) => `proceedings/${code}/analysis`;
const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

/** DELETE that tolerates an empty 204 and keeps the server's reason on refusal (e.g. 409 "I2 uses I1 as a premise"). */
async function del(path: string): Promise<void> {
  const res = await fetch(`/api/${path}`, {
    method: "DELETE",
    credentials: "same-origin",
    headers: { "X-CSRFToken": csrfHeader(), Accept: "application/json" },
  });
  if (!res.ok) {
    let detail = res.statusText;
    let data: Record<string, unknown> | undefined;
    try {
      data = await res.json();
      detail = (data?.detail as string) ?? detail;
    } catch {
      /* no body */
    }
    throw new ApiError(res.status, detail, data);
  }
}

export const proofApi = {
  inferences: (code: string, filter: Record<string, string> = {}) => {
    const q = new URLSearchParams(filter);
    return api<InferencePayload[]>(`${P(code)}/inferences${q.size ? `?${q}` : ""}`);
  },
  inference: (code: string, localId: string) => api<InferencePayload>(`${P(code)}/inferences/${encodeURIComponent(localId)}`),
  createInference: (code: string, body: InferenceIn) => api<InferencePayload>(`${P(code)}/inferences`, json("POST", body)),
  updateInference: (code: string, localId: string, body: InferencePatch) =>
    api<InferencePayload>(`${P(code)}/inferences/${encodeURIComponent(localId)}`, json("PATCH", body)),
  deleteInference: (code: string, localId: string) => del(`${P(code)}/inferences/${encodeURIComponent(localId)}`),

  addGroup: (code: string, localId: string, body: { label: string; kind: GroupKind }) =>
    api<InferencePayload>(`${P(code)}/inferences/${encodeURIComponent(localId)}/groups`, json("POST", body)),
  updateGroup: (code: string, id: number, body: { label?: string; kind?: GroupKind }) =>
    api<InferencePayload>(`${P(code)}/premise-groups/${id}`, json("PATCH", body)),
  deleteGroup: (code: string, id: number) => del(`${P(code)}/premise-groups/${id}`),
  addPremise: (code: string, groupId: number, body: PremiseIn) =>
    api<InferencePayload>(`${P(code)}/premise-groups/${groupId}/premises`, json("POST", body)),
  updatePremise: (code: string, id: number, body: { note?: string; order?: number }) =>
    api<InferencePayload>(`${P(code)}/premises/${id}`, json("PATCH", body)),
  deletePremise: (code: string, id: number) => del(`${P(code)}/premises/${id}`),

  addInferenceSource: (code: string, localId: string, body: SourceIn) =>
    api<unknown>(`${P(code)}/inferences/${encodeURIComponent(localId)}/sources`, json("POST", body)),
  addChallengeSource: (code: string, id: number, body: SourceIn) =>
    api<unknown>(`${P(code)}/challenges/${id}/sources`, json("POST", body)),
  deleteSource: (code: string, id: number) => del(`${P(code)}/reasoning-sources/${id}`),

  challenge: (code: string, id: number) => api<ChallengePayload>(`${P(code)}/challenges/${id}`),
  createChallenge: (code: string, body: ChallengeIn) => api<ChallengePayload>(`${P(code)}/challenges`, json("POST", body)),
  updateChallenge: (
    code: string,
    id: number,
    body: { revision: number; reasoning?: string; review_status?: string; proponent_id?: number | null },
  ) => api<ChallengePayload>(`${P(code)}/challenges/${id}`, json("PATCH", body)),
  deleteChallenge: (code: string, id: number) => del(`${P(code)}/challenges/${id}`),

  /** Pin an authority paragraph to a reasoning step (authorities attach with `inference_id`). */
  attachAuthority: (code: string, pinpointId: number, body: { inference_id: number; role: string; note?: string }) =>
    api<unknown>(`proceedings/${code}/pinpoints/${pinpointId}/uses`, json("POST", body)),
  removeAuthorityUse: (code: string, id: number) => del(`proceedings/${code}/pinpoint-uses/${id}`),
};

// ---------------------------------------------------------------- errors

/** True for a stale-revision refusal: the record changed since it was loaded. */
export function isStale(e: unknown): boolean {
  return e instanceof ApiError && e.status === 409 && (e.data?.code === "stale_revision" || /revision|changed|stale/i.test(e.message));
}

/** The server's words for a failed write. DRF field errors are joined into one line. */
export function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 501) return "Saving reasoning steps is not available on this server yet.";
    const d = e.data;
    if (d && typeof d.detail !== "string") {
      const parts = Object.entries(d)
        .filter(([k]) => k !== "code")
        .map(([k, v]) => `${k === "non_field_errors" ? "" : `${k.replace(/_/g, " ")}: `}${Array.isArray(v) ? v.join(" ") : typeof v === "object" ? JSON.stringify(v) : String(v)}`);
      if (parts.length) return parts.join(" · ");
    }
    return e.message;
  }
  return e instanceof Error ? e.message : String(e);
}

// ---------------------------------------------------------------- cache

export const inferenceKey = (code: string, localId: string) => ["proof-inference", code, localId] as const;
export const challengeKey = (code: string, id: number) => ["proof-challenge", code, id] as const;

/** Re-fetch everything a reasoning write can change, then let the page re-fetch the projection. */
export function useAfterWrite(code: string, onChanged: () => void) {
  const qc = useQueryClient();
  /** `gone`: the key of a record just deleted, dropped from the cache rather than re-fetched (it would 404). */
  return (gone?: readonly unknown[]) => {
    if (gone) qc.removeQueries({ queryKey: gone, exact: true });
    const keep = (q: { queryKey: readonly unknown[] }) => !gone || JSON.stringify(q.queryKey) !== JSON.stringify(gone);
    qc.invalidateQueries({ queryKey: ["proof-inference", code], predicate: keep });
    qc.invalidateQueries({ queryKey: ["proof-challenge", code], predicate: keep });
    qc.invalidateQueries({ queryKey: ["proof-inferences", code] });
    qc.invalidateQueries({ queryKey: ["matrix", code] });
    onChanged();
  };
}

// ---------------------------------------------------------------- picker data

interface PropositionOption {
  id: number;
  local_id: string;
  text: string;
}

/** What the forms offer: this proceeding's propositions, evidence uses, steps, arguments, parties and the claim's
 *  elements. Every list comes from an endpoint that already applies this proceeding's visibility. */
export function usePickerData(code: string, claim: string | undefined, enabled = true) {
  const matrix = useQuery({ ...matrixQuery(code, claim), enabled: enabled && !!claim });
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
    enabled,
  });
  const props = useQuery({
    queryKey: ["propositions", code],
    queryFn: () => api<PropositionOption[]>(`proceedings/${code}/analysis/propositions`),
    enabled,
  });
  const uses = useQuery({
    queryKey: ["evidence-uses", code, "all"],
    queryFn: () => api<EvidenceUse[]>(`proceedings/${code}/evidence-uses`),
    enabled,
  });
  const steps = useQuery({
    queryKey: ["proof-inferences", code],
    queryFn: () => proofApi.inferences(code),
    enabled,
    retry: false,
  });
  const args = useQuery({
    queryKey: ["arguments", code, claim ?? "*"],
    queryFn: () => api<ArgumentRow[]>(`proceedings/${code}/arguments${claim ? `?claim=${encodeURIComponent(claim)}` : ""}`),
    enabled,
  });
  const mclaim = matrix.data?.claims.find((c) => c.local_id === claim);
  const parties: ProceedingParty[] = matrix.data?.parties ?? [];
  return {
    claim: mclaim,
    claims: claims.data ?? [],
    elements: mclaim?.elements ?? [],
    parties,
    propositions: props.data ?? [],
    uses: uses.data ?? [],
    steps: steps.data ?? [],
    arguments: args.data ?? [],
    loading: matrix.isLoading || props.isLoading || uses.isLoading,
  };
}
export type PickerData = ReturnType<typeof usePickerData>;

// ---------------------------------------------------------------- words

export const GROUP_KIND_OPTIONS: { value: GroupKind; label: string; help: string }[] = [
  { value: "joint", label: "Jointly required", help: "Every premise in this group is needed." },
  { value: "alternative", label: "Any one of", help: "Any one premise in this group is enough." },
  { value: "context", label: "Context", help: "Background; not needed for the step." },
];
export const groupKindLabel = (k: GroupKind | string) => GROUP_KIND_OPTIONS.find((o) => o.value === k)?.label ?? k;

export const CHALLENGE_KINDS: { value: ChallengeKind; label: string; help: string; premise: boolean }[] = [
  { value: "contrary_premise", label: "Contrary premise", help: "Says one premise is not so.", premise: true },
  { value: "credibility", label: "Credibility", help: "Questions how far the source behind one premise can be relied on.", premise: true },
  { value: "undercutting", label: "Undercutting", help: "Accepts the premises but disputes that they lead to the conclusion.", premise: false },
  { value: "competing_cause", label: "Competing cause", help: "Offers another explanation for the same outcome.", premise: false },
  { value: "rebuttal", label: "Rebuttal", help: "Puts forward reasons against the conclusion itself.", premise: false },
];
export const challengeKindLabel = (k: string) => CHALLENGE_KINDS.find((o) => o.value === k)?.label ?? k.replace(/_/g, " ");

export const SOURCE_DIRECTIONS: { value: SourceDirection; label: string }[] = [
  { value: "supports", label: "Supports" },
  { value: "challenges", label: "Challenges" },
  { value: "qualifies", label: "Qualifies" },
];

export const REVIEW_TEXT: Record<string, string> = {
  proposed: "Proposed, not yet reviewed",
  reviewed: "Reviewed",
  rejected: "Rejected",
  draft: "Draft",
  final: "Final",
};

/** Flags may arrive as objects (proof map) or bare strings (older matrix payloads). */
export function flagText(f: ProofFlag | string | { text?: string; code?: string }): string {
  return typeof f === "string" ? f : (f.text ?? f.code ?? "");
}

export const useLabel = (u: Pick<EvidenceUse, "label" | "page_start" | "target" | "direction_label" | "quote">) =>
  `${u.label}${u.page_start ? ` p. ${u.page_start}` : ""} · ${u.direction_label} ${u.target}${u.quote ? ` · “${u.quote.slice(0, 70)}${u.quote.length > 70 ? "…" : ""}”` : ""}`;

export const shorten = (s: string, n = 90) => (s.length > n ? `${s.slice(0, n)}…` : s);
