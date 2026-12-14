import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import { useQuery } from "@tanstack/react-query";
import { Alert, Result, Segmented, Skeleton } from "antd";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type ClaimRow, type Proceeding } from "@caseorg/api-client/api";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { SourcePane, useSourceParams } from "@caseorg/viewers/SourcePane";
import { ClaimList } from "../claims/ClaimList";
import { analysisApi, matrixQuery } from "./api";
import "./analysis.css";
import { Inspector } from "./matrix/Inspector";
import { IssueMatrix, type Selection } from "./matrix/IssueMatrix";
import type { MatrixRequest } from "./matrix/matrixMenus";

type RightTab = "details" | "source";

/**
 * Analysis workspace: the claim-element evidence matrix.
 * Left: allegations · centre: the selected allegation's matrix · right: selected row details, or the source.
 * URL: /c/:code/analysis/matrix?claim=A12&proposition=P1 (plus the reader's ?source=&v=&page=&anchor=).
 */
export function AnalysisPage() {
  const { code = "" } = useParams();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const source = useSourceParams();
  const claimId = params.get("claim") ?? undefined;
  const propId = params.get("proposition") ?? undefined;
  const elementId = Number(params.get("element")) || undefined;
  const [rightTab, setRightTab] = useState<RightTab>(source.label ? "source" : "details");
  const [emphasis, setEmphasis] = useState("all");
  const [request, setRequest] = useState<MatrixRequest>();

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
    enabled: !!proceeding,
  });
  const matrix = useQuery({ ...matrixQuery(code, claimId), enabled: !!proceeding && !!claimId });

  // ?proposition=P3 alone (from search or a task): open the allegation it is linked to.
  const propLookup = useQuery({
    queryKey: ["proposition", code, propId],
    queryFn: () => analysisApi.proposition(code, propId!),
    enabled: !!propId && !claimId,
  });
  useEffect(() => {
    if (claimId) return;
    const linked = propLookup.data?.links[0]?.claim;
    const fallback = !propId || propLookup.isError || (propLookup.data && !linked) ? claims.data?.[0]?.local_id : undefined;
    const target = linked ?? fallback;
    if (target) update({ claim: target }, true);
  }, [claimId, propId, propLookup.data, propLookup.isError, claims.data]);

  useEffect(() => {
    if (source.label) setRightTab("source");
  }, [source.label, source.anchor]);

  function update(changes: Record<string, string | undefined>, replace = false) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          if (v === undefined) next.delete(k);
          else next.set(k, v);
        }
        return next;
      },
      { replace },
    );
  }

  const selected: Selection = useMemo(
    () =>
      propId ? { kind: "proposition", localId: propId } : elementId ? { kind: "element", id: elementId } : { kind: "claim" },
    [propId, elementId],
  );
  function select(s: Selection) {
    update({
      proposition: s.kind === "proposition" ? s.localId : undefined,
      element: s.kind === "element" ? String(s.id) : undefined,
    });
    setRightTab("details");
  }

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  const claim = matrix.data?.claims[0];
  const parties = matrix.data?.parties ?? [];

  return (
    <Workspace
      id="analysis"
      limits={{ left: { def: 300, max: 480 }, right: { def: 460, min: 320, max: 900 } }}
      reveal={{ right: [source.label, source.anchor, propId, elementId].filter(Boolean).join("|") || undefined }}
      left={{
        label: "Allegations",
        title: `Allegations${claims.data ? ` · ${claims.data.length}` : ""}`,
        content: (
          <ClaimList
            proceeding={proceeding}
            claims={claims.data}
            loading={claims.isPending}
            selected={claimId}
            onSelect={(id) => navigate(`/c/${code}/analysis/matrix?claim=${encodeURIComponent(id)}`)}
          />
        ),
      }}
      right={{
        label: "Details and source",
        title: "Details and source",
        tabs: [
          {
            key: "details",
            label: "Details",
            children:
              claim && matrix.data ? (
                <Inspector code={code} matrix={matrix.data} claim={claim} selected={selected} onSelect={select} request={request} />
              ) : null,
          },
          { key: "source", label: "Source", children: <SourcePane code={code} claim={claimId} /> },
        ],
        activeTab: rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
      }}
    >
      <div className="an-centre">
        <Toolbar>
          {propId && <RecordLinks code={code} source={`proposition:${propId}`} />}
          <span className="an-tb-title">Evidence matrix</span>
          {claim && (
            <>
              <RefLink to={claimUrl(code, claim.local_id)} title="Open the claim worksheet">
                <span className="mono muted">{claim.local_id}</span>
              </RefLink>
              <span className="an-tb-claim" title={claim.title}>
                {claim.title}
              </span>
              <Link to={`/c/${code}/claims/${encodeURIComponent(claim.local_id)}`} style={{ fontSize: 12 }}>
                Worksheet
              </Link>
              <span className="an-tb-sep" />
              <span className="cl-meta" id="an-emph-label">
                Emphasise
              </span>
              <Segmented
                size="small"
                aria-labelledby="an-emph-label"
                value={emphasis}
                onChange={setEmphasis}
                options={[
                  { value: "all", label: "All" },
                  ...parties
                    .filter((p) => p.role !== "witness")
                    .map((p) => ({ value: String(p.id), label: p.short_name || p.name })),
                ]}
              />
            </>
          )}
        </Toolbar>
        <div className="an-body">
          {!claimId || matrix.isPending ? (
            <Skeleton active style={{ padding: 16 }} />
          ) : matrix.isError ? (
            <Alert type="error" showIcon banner title={(matrix.error as Error).message} />
          ) : claim ? (
            <IssueMatrix
              claim={claim}
              onAsk={(sel, mode) => setRequest((r) => ({ sel, mode, n: (r?.n ?? 0) + 1 }))}
              hasBinders={matrix.data.has_binders}
              selected={selected}
              onSelect={select}
              emphasis={emphasis === "all" ? undefined : Number(emphasis)}
            />
          ) : null}
          <p className="an-foot">
            A work and review aid. Rows record what each side says and what the sources show; nothing here is a finding,
            an admissibility ruling, or a measure of strength. Elements are your own checklist until reviewed against current
            law.
          </p>
        </div>
      </div>
    </Workspace>
  );
}
