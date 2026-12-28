import { ArrowLeftOutlined, BellOutlined, ExportOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Input, Select, Skeleton } from "antd";
import { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { arrowNav } from "../listNav";
import type { AuthorityDetail } from "../types";
import "./research.css";
import { ResearchReader } from "./ResearchReader";
import {
  PAGE_SIZE,
  TREATMENTS,
  type CitingRow,
  type TreatmentFilter,
  type TreatmentOut,
  type TreatmentQuery,
} from "./treatmentTypes";
import { type Update, TREATMENT_KEYS, FILTERS, readQuery, useTreatment, day, search, TreatmentFlag, NewMark, AppealMark, TreatmentCheckButton } from "./treatmentParts";

export function TreatmentSection({
  code,
  authority,
  params,
}: {
  code: string;
  authority: AuthorityDetail;
  params: URLSearchParams;
}) {
  const t = authority.treatment;
  const checked = !!t?.checked_at;
  return (
    <PanelSection title="Still good law?">
      <div className="tr-state">
        {!checked ? <StatusChip tone="warn">Never checked</StatusChip>
          : t!.negative_count ? <StatusChip tone="bad">{t!.negative_count} negative</StatusChip>
            : t!.unreviewed_count ? <StatusChip tone="info">{t!.unreviewed_count} to review</StatusChip>
              : <StatusChip tone="ok">No negative treatment recorded</StatusChip>}
        <Link
          to={search(params, {
            view: "treatment",
            tf: t?.new_count ? "new" : undefined,
            ...Object.fromEntries(TREATMENT_KEYS.filter((k) => k !== "tf").map((k) => [k, undefined])),
          })}
          className="tr-open"
        >
          Open treatment list
        </Link>
      </div>
      {checked && (
        <PropertyList>
          <Prop label="Last checked">{day(t!.checked_at)}</Prop>
            <Prop label="New">
              {t!.new_count ? (
                <span className="tr-count">
                  <BellOutlined aria-hidden /> <span className="num">{t!.new_count}</span> new
                </span>
              ) : (
                <span className="muted">None</span>
              )}
            </Prop>
            <Prop label="Unreviewed">
              <span className="num">{t!.unreviewed_count}</span>
            </Prop>
            <Prop label="Negative">
              {t!.negative_count ? (
                <span className="tr-count tr-neg">
                  <WarningOutlined aria-hidden /> <span className="num">{t!.negative_count}</span> negative
                </span>
              ) : (
                <span className="muted">None recorded</span>
              )}
            </Prop>
        </PropertyList>
      )}
      <TreatmentCheckButton code={code} authority={authority} />
    </PanelSection>
  );
}

// ---------------------------------------------------------------- centre

export function TreatmentCentre({
  code,
  authority,
  authorityId,
  params,
  update,
  onSelect,
  pageItems,
}: {
  code: string;
  authority?: AuthorityDetail;
  authorityId: number;
  params: URLSearchParams;
  update: Update;
  /** A citing case was selected: show the right panel's Treatment tab. */
  onSelect: () => void;
  /** The entries of Case law's ⋯ menu, the same on every view. */
  pageItems: ContextMenuItem[];
}) {
  const more = <MoreMenu label="More case law actions" items={pageItems} />;
  const q = useMemo(() => readQuery(params), [params]);
  const data = useTreatment(code, authorityId, q);
  const sel = params.get("tsel") ?? "";
  const doc = params.get("tdoc") ?? "";
  const name = authority?.style_of_cause ?? "Authority";
  const backToAuthority = search(params, Object.fromEntries(["view", ...TREATMENT_KEYS].map((k) => [k, undefined])));

  if (doc) {
    return (
      <>
        <PageHeader
          lead={<Link to={search(params, { tdoc: undefined })} className="rs-back"><ArrowLeftOutlined aria-hidden /> Citing cases</Link>}
          title={<>{doc} cites <i>{name}</i></>} name={`${doc} cites ${name}`} actions={more} />
        <div className="au-scroll">
          <ResearchReader code={code} citation={doc} />
        </div>
      </>
    );
  }

  const d = data.data;
  return (
    <>
      <PageHeader
        lead={<Link to={backToAuthority} className="rs-back"><ArrowLeftOutlined aria-hidden /> Authority</Link>}
        title={<>Treatment of <i>{name}</i></>} name={`Treatment of ${name}`} sub={authority?.neutral_citation} actions={more} />
      <div className="au-scroll">
        {data.isPending ? (
          <div className="rs-block">
            <Skeleton active />
          </div>
        ) : data.isError ? (
          <div className="rs-pad">
            <Alert type="error" showIcon title="Could not load the treatment list" description={data.error.message} />
          </div>
        ) : !d!.checked_at ? (
          <EmptyState title="Never checked" actions={authority && <TreatmentCheckButton code={code} authority={authority} primary />}>
            A check asks A2AJ which later decisions cite <i>{name}</i>. You read them and record how each one treated it.
            Recorded treatment is shared across all cases.
          </EmptyState>
        ) : (
          <TreatmentList d={d!} q={q} sel={sel} params={params} update={update} onSelect={onSelect} />
        )}
      </div>
    </>
  );
}

function TreatmentList({
  d,
  q,
  sel,
  params,
  update,
  onSelect,
}: {
  d: TreatmentOut;
  q: TreatmentQuery;
  sel: string;
  params: URLSearchParams;
  update: Update;
  onSelect: () => void;
}) {
  // Courts seen so far (the API filters by court code; it doesn't list the codes on its own).
  const courts = useRef(new Map<string, string>());
  for (const r of d.citing) if (r.court_code) courts.current.set(r.court_code, r.court || r.court_code);
  if (q.court && !courts.current.has(q.court)) courts.current.set(q.court, q.court);
  const [year, setYear] = useState(q.year_from);
  const recorded = TREATMENTS.filter((t) => d.counts_by_treatment[t.value]);
  const count = (f: TreatmentFilter) =>
    f === "new" ? d.new_count : f === "unreviewed" ? d.unreviewed_count : f === "appeal_hint" ? d.appeal_hint_count : undefined;

  function commitYear() {
    const y = year.trim();
    if (y !== q.year_from) update({ ty: /^\d{4}$/.test(y) ? y : undefined, tp: undefined }, true);
  }

  function select(r: CitingRow) {
    update({ tsel: r.citation }, true);
    onSelect();
  }

  return (
    <>
      <div className="tr-summary">
        <span>
          <span className="num">{d.citing_total.toLocaleString()}</span> citing case(s) · checked{" "}
          <span className="num">{day(d.checked_at)}</span>
          {d.checked_by && <> by {d.checked_by}</>}
        </span>
        {recorded.length > 0 && (
          <span className="tr-recorded">
            Recorded:{" "}
            {recorded.map((t, i) => (
              <span key={t.value}>
                {i > 0 && " · "}
                <TreatmentFlag treatment={t.value} /> <span className="num">{d.counts_by_treatment[t.value]}</span>
              </span>
            ))}
          </span>
        )}
      </div>
      {d.incomplete && (
        <p className="warn-line tr-banner">
          <span className="dot m-warn" aria-hidden />
          <span>
            <strong>Incomplete list.</strong> A2AJ lists more citing cases than one check fetches (3,000, oldest first), so
            the most recent may be missing. Check CanLII's “Cited by” for the rest.
          </span>
        </p>
      )}
      <div className="rs-filters tr-filters">
        <PickMenu<TreatmentFilter>
          outlined
          label="Show"
          value={q.filter}
          onChange={(v) => update({ tf: v === "all" ? undefined : v, tp: undefined }, true)}
          options={FILTERS.map((f) => {
            const n = count(f.value);
            return { value: f.value, label: n != null ? `${f.label} ${n}` : f.label };
          })}
        />
        <Select
          size="small"
          allowClear
          showSearch
          aria-label="Court"
          placeholder="All courts"
          value={q.court || undefined}
          onChange={(v?: string) => update({ tc: v || undefined, tp: undefined }, true)}
          optionFilterProp="search"
          className="rs-courts"
          popupMatchSelectWidth={280}
          options={[...courts.current].map(([c, name]) => ({
            value: c,
            search: `${name} ${c}`,
            label: (
              <span>
                {name} <span className="mono muted">{c}</span>
              </span>
            ),
          }))}
        />
        <label className="rs-date">
          <span>From year</span>
          <Input
            size="small"
            inputMode="numeric"
            maxLength={4}
            aria-label="From year"
            placeholder="Year"
            className="tr-year-from"
            value={year}
            onChange={(e) => setYear(e.target.value.replace(/\D/g, ""))}
            onPressEnter={commitYear}
            onBlur={commitYear}
          />
        </label>
      </div>
      <div className="au-head tr-head" aria-hidden>
        <span>Citation</span>
        <span>Court</span>
        <span>Year</span>
        <span />
        <span>Treatment</span>
        <span />
      </div>
      {d.citing.length === 0 && <p className="u5-hint rs-pad">No citing case matches these filters.</p>}
      <div onKeyDown={arrowNav} className="tr-list" role="list" aria-label="Citing cases">
        {d.citing.map((r) => (
          <div key={r.citation} role="listitem" className="lr lr--links tr-row" aria-current={r.citation === sel ? "true" : undefined}>
            <RefLink
              to={search(params, { tsel: r.citation, tdoc: r.citation })}
              title={`Read ${r.citation} (through A2AJ)`}
              className="mono tr-cite"
            >
              {r.citation}
            </RefLink>
            <button
              type="button"
              className="lr-hit lr-title tr-court"
              title={r.court || r.court_code}
              aria-current={r.citation === sel ? "true" : undefined}
              aria-label={`${r.citation}, ${r.court || r.court_code}${r.year ? `, ${r.year}` : ""}: record treatment`}
              onClick={() => select(r)}
            >
              {r.court || r.court_code}
            </button>
            <span className="num tr-year">{r.year ?? ""}</span>
            <span className="tr-marks">
              {r.is_new && <NewMark />}
              {r.higher_or_same_court_appeal_hint && <AppealMark />}
            </span>
            <span className="tr-treat">
              {r.review ? <TreatmentFlag treatment={r.review.treatment} /> : <span className="muted">Not reviewed</span>}
            </span>
            <span>
              {r.canlii_url && (
                <a href={r.canlii_url} target="_blank" rel="noopener noreferrer" title={r.canlii_url} className="rs-ext tr-ext">
                  <ExportOutlined aria-hidden /> CanLII
                </a>
              )}
            </span>
          </div>
        ))}
      </div>
      {d.pages > 1 && (
        <div className="tr-pager">
          <Button size="small" disabled={d.page <= 1} onClick={() => update({ tp: d.page > 2 ? String(d.page - 1) : undefined })}>
            Previous
          </Button>
          <span className="muted">
            Page <span className="num">{d.page}</span> of <span className="num">{d.pages}</span> ·{" "}
            <span className="num">{PAGE_SIZE}</span> per page
          </span>
          <Button size="small" disabled={d.page >= d.pages} onClick={() => update({ tp: String(d.page + 1) })}>
            Next
          </Button>
        </div>
      )}
    </>
  );
}

// ---------------------------------------------------------------- right: Treatment tab (the selected citing case)
