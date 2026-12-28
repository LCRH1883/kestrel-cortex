import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Result, Skeleton } from "antd";
import { useCallback, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { useEvidenceAccessRefresh } from "@caseorg/core-web/features/evidence/useEvidenceAccessRefresh";
import { SearchOutlined } from "@caseorg/ui/icons";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import "../analysis.css";
import { exApi, exKeys, isActive, KIND_OPTIONS } from "./api";
import { EarlierExports } from "./EarlierExports";
import { ExportForm } from "./ExportForm";
import { ExportPane } from "./ExportPane";
import { PrintShareHeader } from "./PrintShareTabs";
import { ReportsPage } from "./ReportsPage";
import { isReportKind } from "./reportsApi";
import type { ExportKind } from "./types";
import "./exports.css";

/**
 * Print & share → Presentations: frozen, audience-cleared exports of the working analysis
 * for printing, the court or the offline pack. An export is prepared from the private working analysis; nothing in it
 * is evidence, an exhibit designation or a finding.
 * Centre: three steps (choose, arrange, check and create). Right: the earlier exports (polled while any is being
 * prepared) and the chosen one's status, files and a read-only preview.
 * URL: /c/:code/analysis/exports?kind=&claim=&incident=&compare=&sel=EX1
 */
export function ExportsPage() {
  const [params] = useSearchParams();
  // Print & share → Reports (Word, Excel, PDF of chosen events): ?section=reports
  return params.get("section") === "reports" ? <ReportsPage /> : <PresentationsPage />;
}

function PresentationsPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const rawKind = params.get("kind");
  const kind: ExportKind = KIND_OPTIONS.some((k) => k.value === rawKind) ? (rawKind as ExportKind) : "chronology";
  const sel = params.get("sel");
  const compare = params.getAll("compare").flatMap((c) => c.split(",")).filter(Boolean);
  const [search, setSearch] = useState<string | null>(null);

  const proceedings = useQuery({
    queryKey: ["proceedings"],
    queryFn: () => api<Proceeding[]>("proceedings"),
  });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const ready = !!proceeding;
  const qc = useQueryClient();
  useEvidenceAccessRefresh(useCallback(() => {
    void qc.resetQueries({ queryKey: ["analysis-exports", code] });
  }, [qc, code]));
  const list = useQuery({
    queryKey: exKeys.list(code),
    meta: { dependsOnEvidenceAccess: true },
    queryFn: ({ signal }) => exApi.list(code, signal),
    enabled: ready,
    gcTime: 0,
    staleTime: 0,
    refetchOnWindowFocus: true,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 1,
    refetchInterval: (q) => ((q.state.data ?? []).some(isActive) ? 2000 : false),
  });

  function update(changes: Record<string, string | string[] | undefined>, replace = false) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          next.delete(k);
          for (const one of v === undefined ? [] : [v].flat()) next.append(k, one);
        }
        return next;
      },
      { replace },
    );
  }

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Case not found" subTitle={`There is no case with code ${code}.`} />;
  }

  // Reports have their own tab and list.
  const rows = list.isError ? [] : (list.data ?? []).filter((r) => !isReportKind(r.kind));

  return (
    <>
      <PrintShareHeader code={code} current="presentations" />
      <Workspace
        id="analysis-exports"
        limits={{ right: { def: 380, min: 320, max: 1000 } }}
        reveal={{ right: sel || undefined }}
        right={{
          label: "Earlier exports",
          title: <>Earlier exports <span className="view-tab-count">{rows.length}</span></>,
          extra: (
            <Button size="small" type="text" icon={<SearchOutlined />} aria-label="Search earlier exports" aria-expanded={search !== null}
              title="Search" onClick={() => setSearch(search === null ? "" : null)} />
          ),
          content: (
            <>
              <EarlierExports
                code={code}
                params={params}
                rows={rows}
                pending={list.isPending}
                error={list.error}
                search={search}
                onSearch={setSearch}
                selected={sel}
                onSelect={(r) => update({ sel: r.local_id })}
                onDeleted={(r) => r.local_id === sel && update({ sel: undefined }, true)}
              />
              {sel && <ExportPane code={code} localId={sel} onDeleted={() => update({ sel: undefined }, true)} />}
            </>
          ),
        }}
      >
        {ready ? (
          <ExportForm
            key={code}
            code={code}
            ready={ready}
            seed={{
              kind,
              claim: params.get("claim") ?? undefined,
              incident: params.get("incident") ?? undefined,
              compare,
            }}
            onKindChange={(k) => update({ kind: k === "chronology" ? undefined : k }, true)}
            onCompareChange={(codes) => update({ compare: codes }, true)}
            onCreated={(s) => update({ sel: s.local_id })}
          />
        ) : (
          <div className="ex-pad"><Skeleton active /></div>
        )}
      </Workspace>
    </>
  );
}
