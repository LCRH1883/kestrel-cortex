import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, Result, Skeleton } from "antd";
import { type KeyboardEvent } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import "../analysis.css";
import { errorText, exApi, exKeys, exportUrl, isActive, KIND_OPTIONS, STATUS_MARK } from "./api";
import { ExportForm } from "./ExportForm";
import { useExportMenu } from "./exportMenus";
import { ExportPane } from "./ExportPane";
import { withMenu } from "../../claims/menuKit";
import type { ExportKind, ExportSummary } from "./types";
import "./exports.css";
import { formatDate, formatTime } from "@caseorg/ui/time/zoneTime";

/**
 * "Prepare presentation": frozen, audience-cleared exports of the working analysis
 * for printing, the court or the offline pack. An export is prepared from the private working analysis; nothing in it
 * is evidence, an exhibit designation or a finding.
 * Left: the form (what, audience, scope, dates, frozen binder edition, formats). Centre: the exports as a
 * keyboard-accessible table (polled while any is being prepared). Right: status, files and a read-only preview.
 * URL: /c/:code/analysis/exports?kind=&claim=&incident=&compare=&sel=EX1
 */
export function ExportsPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const rawKind = params.get("kind");
  const kind: ExportKind = KIND_OPTIONS.some((k) => k.value === rawKind) ? (rawKind as ExportKind) : "chronology";
  const sel = params.get("sel");
  const compare = params.getAll("compare");

  const proceedings = useQuery({
    queryKey: ["proceedings"],
    queryFn: () => api<Proceeding[]>("proceedings"),
  });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const ready = !!proceeding;
  const list = useQuery({
    queryKey: exKeys.list(code),
    queryFn: () => exApi.list(code),
    enabled: ready,
    placeholderData: keepPreviousData,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 1,
    refetchInterval: (q) => ((q.state.data ?? []).some(isActive) ? 2000 : false),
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

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  const rows = list.isError ? [] : (list.data ?? []);
  const preparing = rows.filter(isActive).length;

  return (
    <Workspace
      id="analysis-exports"
      limits={{
        left: { def: 300, max: 480 },
        right: { def: 460, min: 340, max: 1000 },
      }}
      reveal={{ right: sel || undefined }}
      left={{
        label: "Prepare a presentation",
        title: "Prepare",
        content: ready ? (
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
            onCreated={(s) => update({ sel: s.local_id })}
          />
        ) : (
          <Skeleton active style={{ padding: 12 }} />
        ),
      }}
      right={{
        label: "Export details",
        title: "Details",
        content: <ExportPane code={code} localId={sel} onDeleted={() => update({ sel: undefined }, true)} />,
      }}
    >
      <div className="an-centre">
        <Toolbar>
          <span className="an-tb-title">Prepare presentation</span>
          {list.data && (
            <span className="cl-meta">
              <span className="num">{rows.length}</span> {rows.length === 1 ? "export" : "exports"}
              {preparing > 0 && (
                <>
                  {" · "}
                  <span className="num">{preparing}</span> being prepared
                </>
              )}
            </span>
          )}
        </Toolbar>
        <div className="an-body">
          <p className="an-note ex-intro">
            Exports are frozen copies prepared from the private working analysis, for printing, the court or the offline
            pack. Nothing in an export is evidence, an exhibit designation or a finding. A shareable edition contains
            only what is cleared for sharing.
          </p>
          {list.isPending && ready ? (
            <Skeleton active style={{ padding: 16 }} />
          ) : list.isError ? (
            <Alert type="error" showIcon banner title={errorText(list.error, "exports")} />
          ) : rows.length === 0 ? (
            <div className="ex-empty">
              <p>No exports yet.</p>
              <p className="an-note">Choose what to prepare in the left panel, then press Prepare.</p>
            </div>
          ) : (
            <ExportTable
              code={code}
              params={params}
              rows={rows}
              selected={sel}
              onSelect={(r) => update({ sel: r.local_id })}
              onDeleted={(r) => r.local_id === sel && update({ sel: undefined }, true)}
            />
          )}
        </div>
      </div>
    </Workspace>
  );
}

function rowKeys(r: ExportSummary, onSelect: (r: ExportSummary) => void) {
  return {
    tabIndex: 0,
    onClick: () => onSelect(r),
    onKeyDown: (e: KeyboardEvent<HTMLTableRowElement>) => {
      if (e.target !== e.currentTarget) return;
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        onSelect(r);
      } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const sib = e.key === "ArrowDown" ? e.currentTarget.nextElementSibling : e.currentTarget.previousElementSibling;
        (sib as HTMLElement | null)?.focus();
      }
    },
  };
}

function ExportTable({
  code,
  params,
  rows,
  selected,
  onSelect,
  onDeleted,
}: {
  code: string;
  params: URLSearchParams;
  rows: ExportSummary[];
  selected: string | null;
  onSelect: (r: ExportSummary) => void;
  onDeleted: (r: ExportSummary) => void;
}) {
  const { bind, menu } = useContextMenuAt();
  const rowMenu = useExportMenu(code, params, onSelect, onDeleted);
  return (
    <div className="mp-table ex-list-table">
      {menu}
      <table aria-label="Exports">
        <caption>Exports · {rows.length}, newest first. Select a row (Enter) to see its files and contents.</caption>
        <thead>
          <tr>
            <th scope="col">ID</th>
            <th scope="col">Title</th>
            <th scope="col">What</th>
            <th scope="col">Audience</th>
            <th scope="col">Status</th>
            <th scope="col">Binder edition</th>
            <th scope="col">Frozen</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={r.local_id}
              aria-selected={selected === r.local_id}
              className={selected === r.local_id ? "mp-sel" : undefined}
              data-key={r.local_id}
              {...withMenu(rowKeys(r, onSelect), bind(() => rowMenu(r)))}
            >
              <td className="ex-id">
                <RefLink to={exportUrl(code, r.local_id, params)}>
                  <span className="id">{r.local_id}</span>
                </RefLink>
              </td>
              <td className="ex-title">
                <div className="mp-cell-title">{r.title}</div>
              </td>
              <td className="ex-meta">{r.kind_label}</td>
              <td className={`ex-meta ex-aud-${r.audience}`}>{r.audience_label}</td>
              <td className="ex-st">
                <span className={`dot ${STATUS_MARK[r.status]}`} aria-hidden /> {r.status_label}
              </td>
              <td className="ex-meta">{r.binder_edition?.label ?? "—"}</td>
              <td className="ex-meta ex-when">
                {r.frozen_at ? (
                  <>
                    <div>{formatDate(r.frozen_at)}</div>
                    <div>{formatTime(r.frozen_at)}</div>
                  </>
                ) : (
                  "—"
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
