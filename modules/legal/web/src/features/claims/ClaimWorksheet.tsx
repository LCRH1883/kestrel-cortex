import { useEvidenceAccessRefresh } from "@caseorg/core-web/features/evidence/useEvidenceAccessRefresh";
import { WarningOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Result, Skeleton } from "antd";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, ApiError, type ClaimRow } from "@caseorg/api-client/api";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { MemoButton, useResearchMemo } from "../authorities/memo/MemoButton";
import { useAiHere } from "@caseorg/core-web/features/ai/aiHere";
import { FindForScope } from "../analysis/suggestions/FindJobs";
import { ProofCheckJob } from "../analysis/suggestions/ProposalJob";
import { TurnIntoTaskModal } from "@caseorg/core-web/features/tasks/TurnIntoTaskModal";
import { ArgumentsTab } from "./ArgumentsTab";
import { ClaimAuthorities } from "./ClaimAuthorities";
import { ClaimChronology } from "./ClaimChronology";
import { ClaimElements } from "./ClaimElements";
import { ClaimHead } from "./ClaimHead";
import { ClaimPleaded } from "./ClaimPleaded";
import { ClaimPositions } from "./ClaimPositions";
import { ClaimRelief, claimReliefQuery } from "./ClaimRelief";
import { FindEvidence } from "./FindEvidence";
import { EvidenceUses } from "./EvidenceUses";
import type { LegalBrief } from "./legalApi";
import { sideSummary } from "../case/parties/sides";

const TABS = ["evidence", "arguments", "chronology", "authorities", "relief"] as const;
type TabKey = (typeof TABS)[number];

interface Props {
  code: string;
  localId: string;
  claims?: ClaimRow[];
}

export const briefQuery = (code: string, localId: string) => ({
  queryKey: ["brief", code, localId],
  meta: { dependsOnEvidenceAccess: true },
  refetchOnMount: "always" as const,
  queryFn: ({ signal }: { signal: AbortSignal }) =>
    api<LegalBrief>(`proceedings/${code}/claims/${localId}/brief`, { signal, cache: "no-store" }),
});

/** The side that brings the claim: the lead party's, or that of a party that alleges it. */
export const claimSide = (b: LegalBrief) => b.advanced_by?.side ?? b.positions.find((p) => p.stance === "alleges")?.party.side;

/** Centre of the workbench: what is pleaded, what each side says, what has to be shown, gaps, then the working tabs. */
export function ClaimWorksheet({ code, localId, claims }: Props) {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const tabParam = params.get("tab") as TabKey | null;
  const tab: TabKey = tabParam && TABS.includes(tabParam) ? tabParam : "evidence";
  const [taskOpen, setTaskOpen] = useState(false);
  // The search for evidence opens from the header, or by itself when a link names the fact to look for.
  const linkFact = params.get("link_fact");
  const [finding, setFinding] = useState(false);
  const findRef = useRef<HTMLDivElement>(null);
  useEffect(() => setFinding(false), [localId]);
  function closeFind() {
    setFinding(false);
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete("link_fact");
      return next;
    }, { replace: true });
  }
  const brief = useQuery(briefQuery(code, localId));
  const qc = useQueryClient();
  useEvidenceAccessRefresh(useCallback(() => {
    void qc.resetQueries({ queryKey: briefQuery(code, localId).queryKey, exact: true });
  }, [qc, code, localId]));
  const relief = useQuery(claimReliefQuery(code, localId));
  // AI jobs for this allegation are offered in the ✦ AI view of the right panel.
  const memo = useResearchMemo(code, localId);
  useAiHere(
    {
      jobsTitle: `For allegation ${localId}`,
      jobs: (
        <>
          <FindForScope code={code} kind="claim" id={localId} name={`allegation ${localId}`} />
          <ProofCheckJob code={code} claim={localId} />
          <MemoButton memo={memo} />
          <p className="ait-jobs-note">Uses this allegation's authorities, sections and arguments. The form opens in this panel.</p>
        </>
      ),
    },
    [code, localId, memo.want],
  );

  function selectTab(key: string) {
    // Kept in the URL (with any open source) so returning to the claim restores it.
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (key === "evidence") next.delete("tab");
        else next.set("tab", key);
        return next;
      },
      { replace: true },
    );
  }

  // ?position=ID (from Inbox → AI suggestions → Created record) points out that party's position.
  const targetPosition = Number(params.get("position")) || null;
  useEffect(() => {
    if (targetPosition && brief.data) {
      document.querySelector(`[data-position-id="${targetPosition}"]`)?.scrollIntoView({ block: "center" });
    }
  }, [targetPosition, brief.data]);

  const go = (id: string) => navigate(`/c/${code}/claims/${id}${tab === "evidence" ? "" : `?tab=${tab}`}`);

  const listed = claims?.find((c) => c.local_id === localId);
  const head = { code, localId, claims, go };

  // Hidden while access is checked again: a passage this person may no longer read must not stay on screen.
  if (brief.isPending || brief.isFetching) {
    return (
      <>
        <ClaimHead {...head} title={listed?.title ?? localId} admitted={listed?.status === "agreed"} />
        <Skeleton active className="cl-wait" />
      </>
    );
  }
  if (brief.isError) {
    const notFound = brief.error instanceof ApiError && brief.error.status === 404;
    return (
      <Result
        status={notFound ? "404" : "error"}
        title={notFound ? `${code} has no allegation ${localId}` : "Could not load this allegation"}
        subTitle={notFound ? undefined : brief.error.message}
      />
    );
  }

  const b = brief.data;
  const uses = b.evidence_uses;
  const bySide = (s: string) => b.arguments.filter((a) => a.side === s).length;
  const brought = sideSummary(b.sides.advanced_by);
  const against = sideSummary(b.sides.against);

  return (
    <div className="cl-sheet">
      <ClaimHead
        {...head}
        title={b.title}
        by={brought ? `Brought by ${brought}` : "No party chosen yet"}
        byTitle={[brought ? `Brought by ${brought}` : "No party chosen yet", against && `against ${against}`].filter(Boolean).join(" · ")}
        admitted={b.status === "agreed"}
        onTask={() => setTaskOpen(true)}
        onFind={() => {
          selectTab("evidence");
          setFinding(true);
          requestAnimationFrame(() => findRef.current?.scrollIntoView({ block: "nearest" }));
        }}
      />
      <ClaimPleaded code={code} brief={b} />
      <ClaimPositions positions={b.positions} target={targetPosition} />
      <ClaimElements code={code} localId={localId} />
      {b.gaps.length > 0 && (
        <div className="cl-callout" role="group" aria-label={`Gaps (${b.gaps.length})`}>
          <WarningOutlined aria-hidden />
          <div>
            <b>{b.gaps.length} {b.gaps.length === 1 ? "gap" : "gaps"}:</b>{" "}
            {b.gaps.length === 1 ? b.gaps[0] : <ul>{b.gaps.map((g) => <li key={g}>{g}</li>)}</ul>}
          </div>
          <Link to={`/c/${code}/analysis/gaps?claim=${encodeURIComponent(localId)}`}>Open {b.gaps.length === 1 ? "gap" : "gaps"}</Link>
        </div>
      )}

      <div className="cl-tabs">
        <ViewTabs
          label="Claim sections"
          controls="claim-section"
          active={tab}
          onSelect={selectTab}
          tabs={[
            { key: "evidence", label: "Evidence", count: uses.length },
            {
              key: "arguments", label: "Arguments", count: b.arguments.length,
              title: `Arguments: ${bySide("ours")} ours, ${bySide("opposing")} opposing${bySide("neutral") ? `, ${bySide("neutral")} neutral` : ""}`,
            },
            { key: "chronology", label: "Chronology", count: b.events.length },
            { key: "authorities", label: "Authorities", count: b.authorities.length },
            { key: "relief", label: "Relief", count: relief.data?.length },
          ]}
        />
      </div>
      <div id="claim-section" role="tabpanel" aria-label={tab}>
        <div hidden={tab !== "evidence"}>
          <div ref={findRef}>
            {(finding || linkFact) && (
              <FindEvidence key={`${code}/${localId}`} code={code} claim={localId} facts={b.evidence_targets ?? []}
                requiresFact={b.evidence_requires_fact} onClose={closeFind} />
            )}
          </div>
          <EvidenceUses code={code} localId={localId} uses={uses} side={claimSide(b)} />
        </div>
        {tab === "arguments" && <ArgumentsTab code={code} brief={b} />}
        {tab === "chronology" && <ClaimChronology code={code} localId={localId} events={b.events} claims={claims} />}
        {tab === "authorities" && <ClaimAuthorities code={code} localId={localId} uses={b.authorities} />}
        {tab === "relief" && <ClaimRelief code={code} localId={localId} items={relief.data ?? []} />}
      </div>
      <TurnIntoTaskModal
        code={code}
        open={taskOpen}
        onClose={() => setTaskOpen(false)}
        defaults={{
          title: `Work on ${b.local_id}: ${b.title}`,
          source_kind: "claim",
          source_label: b.local_id,
          source_url: `/c/${code}/claims/${b.local_id}`,
          claim_local_id: b.local_id,
        }}
      />
    </div>
  );
}
