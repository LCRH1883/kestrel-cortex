import { AiIcon, CheckCircleOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { argumentUrl, authorityUrl, claimUrl } from "@caseorg/ui/links/urls";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { ListRow, StatusChip } from "@caseorg/ui/shell/parts";
import "./research.css";
import { listProposals, proposalCount, type Proposal, type ProposalFilter, type ProposalStatus } from "./types";

/*
 * "AI suggestions" (Law, ?view=proposals): authorities an AI agent proposed with propose_authority.
 * The AI never saves an authority itself; the user reviews each suggestion here and accepts or rejects it.
 * View state lives in the URL so Back/Forward work:
 *   pf  pending|accepted|rejected|all (default pending)   prop  the selected suggestion (id)   ptext=1  its text is open
 */

export type Update = (next: Record<string, string | undefined>, replace?: boolean) => void;

export const FILTERS: { value: ProposalFilter; label: string }[] = [
  { value: "pending", label: "To review" },
  { value: "accepted", label: "Accepted" },
  { value: "rejected", label: "Rejected" },
  { value: "all", label: "All" },
];

const STATUS: Record<ProposalStatus, { tone: "info" | "ok" | "neutral"; word: string }> = {
  pending: { tone: "info", word: "To review" },
  accepted: { tone: "ok", word: "Accepted" },
  rejected: { tone: "neutral", word: "Rejected" },
};

export function isProposalsView(params: URLSearchParams) {
  return params.get("view") === "proposals";
}

export function readFilter(params: URLSearchParams): ProposalFilter {
  const f = params.get("pf");
  return f === "accepted" || f === "rejected" || f === "all" ? f : "pending";
}

export const when = (iso: string | null) => formatDateTime(iso);

function useCount(code: string) {
  return useQuery({
    queryKey: ["research-proposal-count", code],
    queryFn: () => proposalCount(code),
    staleTime: 30_000,
  });
}

export function useProposals(code: string, filter: ProposalFilter, enabled = true) {
  return useQuery({
    queryKey: ["research-proposals", code, filter],
    queryFn: () => listProposals(code, filter),
    enabled,
  });
}

/** The selected suggestion: from the list on screen, else (e.g. just accepted, so gone from "To review") from "all". */
export function useSelected(code: string, params: URLSearchParams) {
  const id = Number(params.get("prop")) || undefined;
  const filter = readFilter(params);
  const list = useProposals(code, filter);
  const inList = list.data?.results.find((p) => p.id === id);
  const all = useProposals(code, "all", !!id && !!list.data && !inList && filter !== "all");
  const proposal = inList ?? all.data?.results.find((p) => p.id === id);
  const pending = !!id && !proposal && (list.isPending || all.isFetching);
  return { id, proposal, pending };
}

export function StatusFlag({ status }: { status: ProposalStatus }) {
  const s = STATUS[status];
  return <StatusChip tone={s.tone}>{s.word}</StatusChip>;
}

export function SavedMarker({
  code,
  existing,
  label = "Already saved",
}: {
  code: string;
  existing: { id: number; citation: string };
  label?: string;
}) {
  return (
    <RefLink
      to={authorityUrl(code, existing.id)}
      title={`Saved as ${existing.citation}. Open the authority`}
      className="rs-saved"
    >
      <CheckCircleOutlined aria-hidden /> {label}
    </RefLink>
  );
}

/** What the suggestion is for: a claim (allegation) and/or an argument, as links. */
export function ForLinks({ code, p }: { code: string; p: Proposal }) {
  if (!p.claim && !p.argument) return <span className="muted">no claim or argument given</span>;
  return (
    <>
      {p.claim && (
        <RefLink to={claimUrl(code, p.claim.local_id)} title={`Open ${p.claim.local_id}`}>
          <span className="mono">{p.claim.local_id}</span> · {p.claim.title}
        </RefLink>
      )}
      {p.claim && p.argument && " · "}
      {p.argument && (
        <RefLink to={argumentUrl(code, p.argument.id)} title="Open the argument">
          {p.argument.title}
        </RefLink>
      )}
    </>
  );
}

export const aiName = (p: Proposal) => [p.provider_name, p.model_id].filter(Boolean).join(" / ") || "AI";

// ---------------------------------------------------------------- left: entry with the pending count

export function ProposalsEntry({ code, selected, onOpen }: { code: string; selected: boolean; onOpen: () => void }) {
  const count = useCount(code);
  const n = count.data?.pending ?? 0;
  return (
    <ListRow
      selected={selected}
      onClick={onOpen}
      title={
        <>
          <AiIcon aria-hidden className="rs-ai-mark" />
          AI suggestions
        </>
      }
      meta={n ? undefined : "None to review"}
      trailing={
        n > 0 ? (
          <span className="rs-badge num" title={`${n} to review`} aria-label={`${n} to review`}>
            <span className="dot m-pending" aria-hidden />
            {n}
          </span>
        ) : undefined
      }
    />
  );
}

// ---------------------------------------------------------------- centre

export function without(params: URLSearchParams, keys: string[]) {
  const s = new URLSearchParams(params);
  for (const k of keys) s.delete(k);
  return s.toString();
}
