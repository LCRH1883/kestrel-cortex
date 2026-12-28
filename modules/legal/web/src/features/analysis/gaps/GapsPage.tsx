import { ExclamationCircleOutlined, PrinterOutlined } from "@caseorg/ui/icons";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, Result, Select, Skeleton } from "antd";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { CoverageButton, usePresentHref } from "../AnalysisLayout";
import "../analysis.css";
import { useReportCoverage } from "../insights/CoverageNote";
import type { GapRow, GapType } from "../insights/types";
import { proofApi, proofKeys } from "../proof/api";
import { errorText, GAP_TYPE_LABELS, gapsApi, gapsKeys, gapsQuery, impactTargetOf, STATE_OPTIONS, type GapState, type ImpactTarget } from "./api";
import type { GapTab } from "./gapMenus";
import { GapPane } from "./GapPane";
import { GapTable } from "./GapTable";
import { stateCounts } from "./gapWords";
import { ImpactPane } from "./ImpactPane";
import { OriginsPane } from "./OriginsPane";
import "./gaps.css";

/**
 * Analysis gaps: workflow prompts about what is not yet recorded — a premise without
 * a supporting source, an element without authority, an unknown date, a possible common origin not yet reviewed.
 * A gap is never a finding that something is false or fails.
 * Tabs: state. Filter bar: gap type with counts, claim. Centre: the gaps as a keyboard-accessible table.
 * Right: Gap (turn it into a task, defer it or record it as not pursued) | Review impact | Source origins.
 * URL: /c/:code/analysis/gaps?type=&claim=&state=open|tasked|not_pursued|all&sel=<gap key>&origin=<SO local id>
 *      &prop=<P local id> | inference=<I local id> | use=<id> (review impact target).
 */
export function GapsPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const present = usePresentHref();
  // The app remembers a screen's last address, so a value it does not know must not stay in the way.
  const type = Object.keys(GAP_TYPE_LABELS).find((t) => t === params.get("type"));
  const claim = params.get("claim") ?? undefined;
  const state: GapState = STATE_OPTIONS.find((o) => o.value === params.get("state"))?.value ?? "open";
  const sel = params.get("sel");
  const urlImpact: ImpactTarget | null = params.get("prop")
    ? { kind: "prop", id: params.get("prop")! }
    : params.get("inference")
      ? { kind: "inference", id: params.get("inference")! }
      : params.get("use")
        ? { kind: "use", id: params.get("use")! }
        : null;
  // ?origin=SO1 (overview "common sources" rows): open Source origins on that group.
  const originParam = params.get("origin") ?? null;
  const originCandidate = params.get("candidate");
  const [rightTab, setRightTab] = useState<GapTab>(urlImpact ? "impact" : originParam || originCandidate ? "origins" : "gap");

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const ready = !!proceeding;
  const claims = useQuery({ queryKey: proofKeys.claims(code), queryFn: () => proofApi.claims(code), enabled: ready });
  const q = gapsQuery({ type, claim, state });
  const gaps = useQuery({
    queryKey: gapsKeys.gaps(code, q),
    queryFn: () => gapsApi.gaps(code, q),
    enabled: ready,
    placeholderData: keepPreviousData,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 1,
  });
  // Counts per type ignore the type filter: read them from the same state/claim without it.
  const qAll = gapsQuery({ claim, state });
  const allTypes = useQuery({
    queryKey: gapsKeys.gaps(code, qAll),
    queryFn: () => gapsApi.gaps(code, qAll),
    enabled: ready && !!type,
    placeholderData: keepPreviousData,
    retry: false,
  });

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

  const data = gaps.isError ? undefined : gaps.data;
  useReportCoverage(data?.coverage, "gp-coverage");
  const rows = useMemo(() => data?.rows ?? [], [data]);
  // Every tab's count comes from the list of all gaps for the same type and claim (unknown when it was cut short).
  const qEvery = gapsQuery({ type, claim, state: "all" });
  const every = useQuery({
    queryKey: gapsKeys.gaps(code, qEvery),
    queryFn: () => gapsApi.gaps(code, qEvery),
    enabled: ready,
    placeholderData: keepPreviousData,
    retry: false,
  });
  const perState = every.data && !every.data.truncated ? stateCounts(every.data.rows) : undefined;
  const selected = rows.find((r) => r.key === sel) ?? null;
  const counts = (type ? allTypes.data?.counts : data?.counts) ?? {};
  const selectedImpact = selected ? impactTargetOf(selected.target) : null;
  const impact = urlImpact ?? selectedImpact;

  useEffect(() => {
    if (urlImpact) setRightTab("impact");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlImpact?.kind, urlImpact?.id]);

  useEffect(() => {
    if (originParam || originCandidate) setRightTab("origins");
  }, [originParam, originCandidate]);

  function select(r: GapRow) {
    update({ sel: r.key, prop: undefined, inference: undefined, use: undefined, origin: undefined, candidate: undefined });
    // Stay on the open tab when it still applies to the new row.
    if (rightTab === "impact" && !impactTargetOf(r.target)) setRightTab(r.type === "provenance" ? "origins" : "gap");
  }

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  const typeKeys = (Object.keys(GAP_TYPE_LABELS) as GapType[]).filter((t) => (counts[t] ?? 0) > 0 || t === type);
  const labelOf = (t: GapType) => rows.find((r) => r.type === t)?.type_label ?? GAP_TYPE_LABELS[t];

  const claimTitle = (id: string) => claims.data?.find((c) => c.local_id === id)?.title;

  return (
    <>
      <PageHeader
        title="Missing evidence"
        sub="A gap is a prompt for work, never a finding"
        actions={
          <>
            <CoverageButton />
            {present && (
              <MoreMenu label="More actions for missing evidence"
                items={[{ key: "present", label: "Prepare presentation", icon: <PrinterOutlined />, onSelect: () => navigate(present) }]} />
            )}
          </>
        }
      />
      <PageTabs>
        <ViewTabs
          label="Gaps by state"
          controls="gaps-list"
          active={state}
          onSelect={(key) => update({ state: key === "open" ? undefined : key, sel: undefined })}
          tabs={STATE_OPTIONS.map((o) => ({ key: o.value, label: o.label, title: o.hint, count: perState?.[o.value] }))}
        />
      </PageTabs>
      <Workspace
        id="analysis-gaps"
        limits={{ right: { def: 348, min: 320, max: 760 } }}
        reveal={{ right: [sel, urlImpact?.id].filter(Boolean).join("|") || undefined }}
        right={{
          label: "Gap details",
          title: "Gap details",
          tabs: [
            {
              key: "gap",
              label: "Gap",
              children: (
                <GapPane
                  code={code}
                  gap={selected}
                  claimTitle={selected?.claim ? claimTitle(selected.claim) : undefined}
                  onChanged={() => gaps.refetch()}
                  onImpact={selectedImpact ? () => setRightTab("impact") : undefined}
                />
              ),
            },
            { key: "impact", label: "Review impact", children: <ImpactPane code={code} target={impact} /> },
            {
              key: "origins",
              label: "Source origins",
              children: (
                <OriginsPane
                  code={code}
                  focusKey={originCandidate ?? (selected?.type === "provenance" ? candidateKeyOf(selected.key) : null)}
                  focusGroup={originParam}
                />
              ),
            },
          ],
          activeTab: rightTab,
          onTabChange: (k) => setRightTab(k as GapTab),
        }}
      >
        <div className="an-centre" id="gaps-list">
          <FilterBar
            label="Gap filters"
            fields={[{
              key: "type", label: "Gap type", section: "Gap type", multiple: false,
              options: typeKeys.map((t) => ({ value: t, label: labelOf(t), count: counts[t] ?? 0 })),
            }]}
            value={{ type: type ? [type] : [] }}
            onChange={(next) => update({ type: next.type?.[0], sel: undefined })}
            onClearAll={() => update({ type: undefined, claim: undefined, sel: undefined })}
            trailing={
              <>
                {data && <span className="num" role="status">{rows.length} {rows.length === 1 ? "gap" : "gaps"}</span>}
                <Select
                  allowClear
                  showSearch={{ optionFilterProp: "label" }}
                  placeholder="Any claim"
                  aria-label="Allegation"
                  className="gp-claim-pick"
                  popupMatchSelectWidth={340}
                  value={claim ?? null}
                  onChange={(v: string | null) => update({ claim: v ?? undefined, sel: undefined })}
                  options={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
                />
              </>
            }
          />
          {data?.truncated && (
            <p className="mp-truncated" role="status">
              <ExclamationCircleOutlined aria-hidden /> Showing the first 500 gaps. Narrow by type or claim.
            </p>
          )}
          <div className="an-body">
            {gaps.isPending ? (
              <Skeleton active className="gp-wait" />
            ) : gaps.isError ? (
              <Alert type="error" showIcon banner title={errorText(gaps.error, "gaps")} />
            ) : rows.length === 0 ? (
              <EmptyState title="No gaps in this view.">
                Nothing listed here does not mean the case is complete: gaps only cover what the workspace can check
                (sources, authorities, dates, processing, origins and binders).
              </EmptyState>
            ) : (
              <GapTable
                code={code}
                rows={rows}
                selected={sel}
                onSelect={select}
                onShow={(r, tab) => {
                  select(r);
                  setRightTab(tab);
                }}
              />
            )}
          </div>
        </div>
      </Workspace>
    </>
  );
}

/** "origin:<candidate key>:provenance" → the candidate key. */
function candidateKeyOf(gapKey: string) {
  return gapKey.replace(/^origin:/, "").replace(/:provenance$/, "");
}
