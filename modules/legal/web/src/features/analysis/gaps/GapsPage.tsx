import { ExclamationCircleOutlined } from "@ant-design/icons";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, Result, Select, Skeleton } from "antd";
import { useEffect, useMemo, useState, type KeyboardEvent, type ReactNode } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { ListRow, PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import "../analysis.css";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, taskUrl } from "@caseorg/ui/links/urls";
import { useReportCoverage } from "../insights/CoverageNote";
import type { GapRow, GapType } from "../insights/types";
import { proofApi, proofKeys } from "../proof/api";
import { errorText, GAP_TYPE_LABELS, gapsApi, gapsKeys, gapsQuery, impactTargetOf, STATE_OPTIONS, type GapState, type ImpactTarget } from "./api";
import { appPath } from "../keyEvents/ui";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { withMenu } from "../../claims/menuKit";
import { GapPane } from "./GapPane";
import { useGapMenu } from "./gapMenus";
import { TargetText } from "./TargetText";
import { ImpactPane } from "./ImpactPane";
import { OriginsPane } from "./OriginsPane";
import "./gaps.css";

type RightTab = "gap" | "impact" | "origins";

/**
 * Analysis gaps: workflow prompts about what is not yet recorded — a premise without
 * a supporting source, an element without authority, an unknown date, a possible common origin not yet reviewed.
 * A gap is never a finding that something is false or fails.
 * Left: state, gap types with counts, allegation. Centre: the gaps as a keyboard-accessible table.
 * Right: Gap (turn it into a task, defer it or record it as not pursued) | Review impact | Source origins.
 * URL: /c/:code/analysis/gaps?type=&claim=&state=open|tasked|not_pursued|all&sel=<gap key>&origin=<SO local id>
 *      &prop=<P local id> | inference=<I local id> | use=<id> (review impact target).
 */
export function GapsPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const type = params.get("type") ?? undefined;
  const claim = params.get("claim") ?? undefined;
  const state = (params.get("state") as GapState | null) ?? "open";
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
  const [rightTab, setRightTab] = useState<RightTab>(urlImpact ? "impact" : originParam || originCandidate ? "origins" : "gap");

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
  const selected = rows.find((r) => r.key === sel) ?? null;
  const counts = (type ? allTypes.data?.counts : data?.counts) ?? {};
  const total = Object.values(counts).reduce((a, b) => a + (b ?? 0), 0);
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

  return (
    <Workspace
      id="analysis-gaps"
      limits={{ left: { def: 300, max: 440 }, right: { def: 420, min: 320, max: 760 } }}
      reveal={{ right: [sel, urlImpact?.id].filter(Boolean).join("|") || undefined }}
      left={{
        label: "Filters",
        title: "Filters",
        content: (
          <div className="mp-filters gp-filters">
            <PanelSection title="State">
              {STATE_OPTIONS.map((s) => (
                <ListRow
                  key={s.value}
                  selected={state === s.value}
                  title={s.label}
                  aria-description={s.hint}
                  onClick={() => update({ state: s.value === "open" ? undefined : s.value, sel: undefined })}
                />
              ))}
            </PanelSection>
            <PanelSection title="Gap types" count={total}>
              <ListRow
                selected={!type}
                title="All types"
                trailing={<span className="num">{total}</span>}
                onClick={() => update({ type: undefined, sel: undefined })}
              />
              {typeKeys.length === 0 && data && <div className="an-pad an-none">No gaps in this state.</div>}
              {typeKeys.map((t) => (
                <ListRow
                  key={t}
                  selected={type === t}
                  title={labelOf(t)}
                  trailing={<span className="num">{counts[t] ?? 0}</span>}
                  onClick={() => update({ type: type === t ? undefined : t, sel: undefined })}
                />
              ))}
            </PanelSection>
            <PanelSection title="Allegation">
              <div className="an-pad mp-field">
                <Select
                  size="small"
                  allowClear
                  showSearch
                  optionFilterProp="label"
                  placeholder="All allegations"
                  aria-label="Allegation"
                  style={{ width: "100%" }}
                  value={claim ?? null}
                  onChange={(v: string | null) => update({ claim: v ?? undefined, sel: undefined })}
                  options={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
                />
              </div>
            </PanelSection>
            <p className="an-note an-pad">
              A gap is a prompt for work still to do — something not yet recorded or reviewed. It is never a finding that
              a fact is false or that an argument fails.
            </p>
          </div>
        ),
      }}
      right={{
        label: "Gap details",
        title: "Gap details",
        tabs: [
          {
            key: "gap",
            label: "Gap",
            children: <GapPane code={code} gap={selected} onChanged={() => gaps.refetch()} />,
          },
          {
            key: "impact",
            label: "Review impact",
            children: <ImpactPane code={code} target={impact} />,
          },
          {
            key: "origins",
            label: "Source origins",
            children: <OriginsPane code={code}
                focusKey={originCandidate ?? (selected?.type === "provenance" ? candidateKeyOf(selected.key) : null)}
                focusGroup={originParam}
              />,
          },
        ],
        activeTab: rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
      }}
    >
      <div className="an-centre">
        <Toolbar>
          <span className="an-tb-title">Gaps</span>
          {data && (
            <span className="cl-meta">
              <span className="num">{rows.length}</span> {rows.length === 1 ? "gap" : "gaps"}
              {" · "}
              {STATE_OPTIONS.find((s) => s.value === state)?.label.toLowerCase()}
              {type ? ` · ${labelOf(type as GapType)}` : ""}
              {claim ? ` · ${claim}` : ""}
            </span>
          )}
          {data?.truncated && (
            <span className="mp-truncated" role="status">
              <ExclamationCircleOutlined aria-hidden /> Showing the first 500 gaps. Narrow by type or allegation.
            </span>
          )}
        </Toolbar>
        <div className="an-body">
          {gaps.isPending ? (
            <Skeleton active style={{ padding: 16 }} />
          ) : gaps.isError ? (
            <Alert type="error" showIcon banner title={errorText(gaps.error, "gaps")} />
          ) : rows.length === 0 ? (
            <div className="gp-empty">
              <p>No gaps in this view.</p>
              <p className="an-note">
                Nothing listed here does not mean the case is complete: gaps only cover what the workspace can check
                (sources, authorities, dates, processing, origins and binders).
              </p>
            </div>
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
  );
}

function rowKeys(r: GapRow, onSelect: (r: GapRow) => void) {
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

/** "origin:<candidate key>:provenance" → the candidate key. */
function candidateKeyOf(gapKey: string) {
  return gapKey.replace(/^origin:/, "").replace(/:provenance$/, "");
}

function taskText(r: GapRow) {
  if (!r.task) return "No task";
  if (r.task.status === "not_pursued") return "Not pursued";
  return `Task: ${r.task.status_label}`;
}

/**
 * The gap's target with its reference as a link. Only the ID ("P2", "A12") is the link when there is one, so a click
 * on the rest of the cell still selects the row; a target without an ID links its whole label.
 */
function TargetRef({ t }: { t: GapRow["target"] }) {
  const href = t.href ? appPath(t.href) : null;
  const lead = t.local_id ?? /^([A-Z]{1,3}-?\d+)(?=[:\s])/.exec(t.label)?.[1];
  if (!href) return <TargetText t={t} />;
  if (!lead) {
    return (
      <RefLink to={href} title={`Open ${t.label}`}>
        {t.label}
      </RefLink>
    );
  }
  const rest = t.label.startsWith(lead) ? t.label.slice(lead.length) : ` ${t.label}`;
  return (
    <>
      <RefLink to={href} title={`Open ${t.label}`}>
        <span className="id">{lead}</span>
      </RefLink>
      {rest}
    </>
  );
}

/** A long cell clamped to a few lines; the full text stays in the tooltip. */
function Clamp({ text, lines = 3, children }: { text: string; lines?: 2 | 3; children?: ReactNode }) {
  return (
    <div className={`gp-clamp gp-clamp-${lines}`} title={text}>
      {children ?? text}
    </div>
  );
}

function GapTable({
  code,
  rows,
  selected,
  onSelect,
  onShow,
}: {
  code: string;
  rows: GapRow[];
  selected: string | null;
  onSelect: (r: GapRow) => void;
  onShow: (r: GapRow, tab: RightTab) => void;
}) {
  const { bind, menu } = useContextMenuAt();
  const rowMenu = useGapMenu(code, onShow);
  return (
    <div className="mp-table gp-table">
      <table aria-label="Analysis gaps">
        <caption>
          Gaps · {rows.length}. Select a row (Enter) to turn it into a task, defer it or record it as not pursued.
        </caption>
        <colgroup>
          <col className="gp-col-prompt" />
          <col />
          <col className="gp-col-claim" />
          <col className="gp-col-task" />
        </colgroup>
        <thead>
          <tr>
            <th scope="col">Gap and prompt</th>
            <th scope="col">About</th>
            <th scope="col">Allegation</th>
            <th scope="col">Task</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={r.key}
              aria-selected={selected === r.key}
              className={selected === r.key ? "mp-sel" : undefined}
              data-key={r.key}
              {...withMenu(rowKeys(r, onSelect), bind(() => rowMenu(r)))}
            >
              <td>
                <div className="gp-type" title={r.type_label}>{r.type_label}</div>
                <Clamp text={r.message} lines={2}>
                  <span className="mp-cell-title">{r.message}</span>
                </Clamp>
              </td>
              <td>
                <Clamp text={r.target.label}>
                  <TargetRef t={r.target} />
                </Clamp>
              </td>
              <td>
                {r.claim ? (
                  <RefLink to={claimUrl(code, r.claim)} title={`Open allegation ${r.claim}`}>
                    <span className="id">{r.claim}</span>
                  </RefLink>
                ) : (
                  "—"
                )}
              </td>
              <td className={r.task ? "gp-task gp-task-on" : "gp-task"}>
                {r.task && r.task.status !== "not_pursued" ? (
                  <RefLink to={taskUrl(code, r.task.id)} title={r.task.title ? `Open task: ${r.task.title}` : "Open the task"}>
                    {taskText(r)}
                  </RefLink>
                ) : (
                  taskText(r)
                )}
                {r.task?.status === "not_pursued" && r.task.rationale && (
                  <div className="cl-meta gp-rationale" title={r.task.rationale}>
                    {r.task.rationale}
                  </div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {menu}
    </div>
  );
}
