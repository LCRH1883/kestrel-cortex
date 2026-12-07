import {
  ArrowLeftOutlined,
  BellOutlined,
  CheckCircleOutlined,
  ExportOutlined,
  FileTextOutlined,
  InfoCircleOutlined,
  RiseOutlined,
  WarningOutlined,
} from "@ant-design/icons";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Popconfirm, Radio, Segmented, Select, Skeleton } from "antd";
import { useMemo, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { arrowNav } from "../listNav";
import type { AuthorityDetail } from "../types";
import "./research.css";
import { ResearchReader } from "./ResearchView";
import { isDisabled, researchError } from "./types";
import {
  clearCitingReview,
  getTreatment,
  PAGE_SIZE,
  runTreatmentCheck,
  saveCitingReview,
  treatmentInfo,
  TREATMENTS,
  type CitingRow,
  type Treatment,
  type TreatmentFilter,
  type TreatmentOut,
  type TreatmentQuery,
  type TreatmentSummary,
} from "./treatmentTypes";
import { formatDate } from "@caseorg/ui/time/zoneTime";

/*
 * Treatment check (Arguments & law, ?view=treatment&id=<authority>): the later cases citing a saved authority,
 * listed by A2AJ, and how each treated it, as recorded by the user. View state lives in the URL so Back/Forward work:
 *   tf  all|new|unreviewed|reviewed|appeal_hint (default all)   tc  court code   ty  from year   tp  page
 *   tsel  the selected citing case (citation)   tdoc  the citing case open in the reader (citation)
 *
 * Only "Check for citing cases" reaches A2AJ (it sends the citation and nothing else); the list itself comes from
 * the last stored check. Opening a citing case's text is a read through Find case law, also on a click.
 */

type Update = (next: Record<string, string | undefined>, replace?: boolean) => void;

export const TREATMENT_KEYS = ["tf", "tc", "ty", "tp", "tsel", "tdoc"];

const FILTERS: { value: TreatmentFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "new", label: "New" },
  { value: "unreviewed", label: "Unreviewed" },
  { value: "reviewed", label: "Reviewed" },
  { value: "appeal_hint", label: "Possible appeal" },
];

export function isTreatmentView(params: URLSearchParams) {
  return params.get("view") === "treatment";
}

function readQuery(params: URLSearchParams): TreatmentQuery {
  const f = params.get("tf");
  return {
    filter: FILTERS.some((x) => x.value === f) ? (f as TreatmentFilter) : "all",
    court: params.get("tc") ?? "",
    year_from: params.get("ty") ?? "",
    page: Math.max(1, Number(params.get("tp")) || 1),
  };
}

function useTreatment(code: string, authorityId: number, q: TreatmentQuery) {
  return useQuery({
    queryKey: ["treatment", code, authorityId, q],
    queryFn: () => getTreatment(code, authorityId, q),
    placeholderData: keepPreviousData,
    retry: false,
  });
}

/** The local calendar date (YYYY-MM-DD) of a server timestamp, so it matches dates kept as local days. */
function day(iso: string | null) {
  if (!iso) return "";
  return formatDate(iso, iso.slice(0, 10));
}

/** Everything that shows treatment counts: the authority, the list, and the stored check. */
function useRefreshTreatment(code: string, authorityId: number) {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ["treatment", code, authorityId] });
    qc.invalidateQueries({ queryKey: ["authority", code, authorityId] });
    qc.invalidateQueries({ queryKey: ["authorities", code] });
  };
}

function search(params: URLSearchParams, next: Record<string, string | undefined>) {
  const s = new URLSearchParams(params);
  for (const [k, v] of Object.entries(next)) {
    if (v) s.set(k, v);
    else s.delete(k);
  }
  return `?${s}`;
}

// ---------------------------------------------------------------- marks (word + icon or shaped mark, never colour alone)

export function TreatmentFlag({ treatment }: { treatment: Treatment }) {
  const t = treatmentInfo(treatment);
  return (
    <span className="u5-flag tr-flag">
      <span className={`dot ${t.dot}`} aria-hidden />
      {t.label}
    </span>
  );
}

function NewMark() {
  return (
    <span className="tr-tag" title="Not in the previous check">
      <BellOutlined aria-hidden /> New
    </span>
  );
}

function AppealMark() {
  return (
    <span className="tr-tag" title="A higher court cites this decision: it may be an appeal of it. Read it to check.">
      <RiseOutlined aria-hidden /> Possible appeal — check
    </span>
  );
}

/** Small markers for an authority list row: negative treatment recorded, new citing cases. */
export function TreatmentListMarks({ t }: { t?: TreatmentSummary }) {
  if (!t || (!t.negative_count && !t.new_count)) return null;
  return (
    <>
      {t.negative_count > 0 && (
        <span
          className="num tr-list-mark tr-neg"
          title="Negative treatment recorded"
          aria-label={`Negative treatment recorded: ${t.negative_count}`}
        >
          <WarningOutlined aria-hidden />
          {t.negative_count}
        </span>
      )}
      {t.new_count > 0 && (
        <span
          className="num tr-list-mark"
          title={`${t.new_count} new citing case(s) from the last check`}
          aria-label={`${t.new_count} new citing case(s)`}
        >
          <BellOutlined aria-hidden />
          {t.new_count}
        </span>
      )}
    </>
  );
}

// ---------------------------------------------------------------- the check (one outbound request, on a click)

function checkError(e: unknown) {
  if (e instanceof ApiError && e.status === 400) return e.message || "This authority has no neutral citation to check.";
  if (e instanceof ApiError && e.status === 404) return e.message || "A2AJ doesn't know this citation.";
  return researchError(e);
}

function TreatmentCheckButton({ code, authority, primary }: { code: string; authority: AuthorityDetail; primary?: boolean }) {
  const refresh = useRefreshTreatment(code, authority.id);
  const [result, setResult] = useState<TreatmentOut | null>(null);
  const check = useMutation({
    mutationFn: () => runTreatmentCheck(code, authority.id),
    onMutate: () => setResult(null),
    onSuccess: (r) => {
      setResult(r);
      refresh();
    },
  });
  const cite = authority.neutral_citation;
  return (
    <div className="tr-check">
      <Button
        size="small"
        type={primary ? "primary" : "default"}
        loading={check.isPending}
        disabled={!cite}
        onClick={() => check.mutate()}
      >
        Check for citing cases
      </Button>
      <div className="tr-hint">
        <InfoCircleOutlined aria-hidden />{" "}
        {cite ? (
          <>
            Sends only the citation <span className="mono">{cite}</span> to A2AJ — nothing from your case files. A2AJ
            lists the cases that cite it; you record how each one treated it.
          </>
        ) : (
          "Needs a neutral citation (e.g. 2014 SCC 71). Add one with Edit."
        )}
      </div>
      {result && (
        <div className="rs-done" role="status">
          <CheckCircleOutlined aria-hidden />{" "}
          <span>
            <b>Checked.</b> <span className="num">{result.citing_total}</span> citing case(s),{" "}
            <span className="num">{result.new_count}</span> new.
          </span>
        </div>
      )}
      {check.isError &&
        (isDisabled(check.error) ? (
          <p className="warn-line tr-warn">
            <span className="dot m-warn" aria-hidden />
            <span>
              <strong>Case-law search is off.</strong> Turn it on in <Link to="?view=research">Find case law</Link>, then
              check again.
            </span>
          </p>
        ) : (
          <Alert type="error" showIcon title="Could not check" description={checkError(check.error)} />
        ))}
    </div>
  );
}

// ---------------------------------------------------------------- right: Details → Treatment section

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
    <PanelSection title="Treatment">
      <PropertyList>
        <Prop label="Last checked">
          {checked ? <span className="num">{day(t!.checked_at)}</span> : <span className="muted">Never checked</span>}
        </Prop>
        {checked && (
          <>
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
          </>
        )}
      </PropertyList>
      <div className="tr-actions">
        <Link
          to={search(params, {
            view: "treatment",
            tf: t?.new_count ? "new" : undefined,
            ...Object.fromEntries(TREATMENT_KEYS.filter((k) => k !== "tf").map((k) => [k, undefined])),
          })}
          className="tr-open"
        >
          <FileTextOutlined aria-hidden /> Open treatment list
        </Link>
      </div>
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
}: {
  code: string;
  authority?: AuthorityDetail;
  authorityId: number;
  params: URLSearchParams;
  update: Update;
  /** A citing case was selected: show the right panel's Treatment tab. */
  onSelect: () => void;
}) {
  const q = useMemo(() => readQuery(params), [params]);
  const data = useTreatment(code, authorityId, q);
  const sel = params.get("tsel") ?? "";
  const doc = params.get("tdoc") ?? "";
  const name = authority?.style_of_cause ?? "Authority";
  const backToAuthority = search(params, Object.fromEntries(["view", ...TREATMENT_KEYS].map((k) => [k, undefined])));

  if (doc) {
    return (
      <>
        <Toolbar>
          <Link to={search(params, { tdoc: undefined })} className="rs-back">
            <ArrowLeftOutlined aria-hidden /> Citing cases
          </Link>
          <h1 className="au-title rs-title" title={`${doc} cites ${name}`}>
            <span className="mono">{doc}</span> <span className="muted">cites</span> <i>{name}</i>
          </h1>
          <span className="u5-tb-fill" />
        </Toolbar>
        <div className="au-scroll">
          <ResearchReader code={code} citation={doc} />
        </div>
      </>
    );
  }

  const d = data.data;
  return (
    <>
      <Toolbar>
        <Link to={backToAuthority} className="rs-back">
          <ArrowLeftOutlined aria-hidden /> Authority
        </Link>
        <h1 className="au-title rs-title" title={`Treatment of ${name}`}>
          Treatment of <i>{name}</i>
        </h1>
        <span className="mono muted u5-tb-fill">{authority?.neutral_citation}</span>
      </Toolbar>
      <div className="au-scroll">
        {data.isPending ? (
          <div style={{ padding: 16 }}>
            <Skeleton active />
          </div>
        ) : data.isError ? (
          <div className="rs-pad">
            <Alert type="error" showIcon title="Could not load the treatment list" description={data.error.message} />
          </div>
        ) : !d!.checked_at ? (
          <div className="rs-off">
            <h2 className="rs-off-title">Never checked</h2>
            <p>
              A check asks A2AJ which later decisions cite <i>{name}</i>. You then read them and record how each one treated
              it. Recorded treatment is shared across all cases.
            </p>
            {authority && <TreatmentCheckButton code={code} authority={authority} primary />}
          </div>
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
        <Segmented<TreatmentFilter>
          size="small"
          aria-label="Show"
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
            placeholder="e.g. 2015"
            style={{ width: 80 }}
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

export function TreatmentReviewPanel({
  code,
  authorityId,
  params,
}: {
  code: string;
  authorityId: number;
  params: URLSearchParams;
}) {
  const citation = params.get("tsel") ?? "";
  const q = useMemo(() => readQuery(params), [params]);
  const data = useTreatment(code, authorityId, q);
  // Kept after a save, so the case stays here when the filter (e.g. "Unreviewed") drops it from the list.
  const [saved, setSaved] = useState<CitingRow | null>(null);
  if (!citation) return <p className="u5-hint">Select a citing case in the list to record how it treated this authority.</p>;
  const row = data.data?.citing.find((r) => r.citation === citation) ?? (saved?.citation === citation ? saved : undefined);
  if (!row && data.isPending) return <p className="u5-hint">Loading…</p>;
  if (!row)
    return (
      <p className="u5-hint">
        <span className="mono">{citation}</span> is not in the list shown. Change the filters to find it.
      </p>
    );
  return (
    <ReviewForm
      key={row.citation}
      code={code}
      authorityId={authorityId}
      row={row}
      params={params}
      onSaved={setSaved}
    />
  );
}

function ReviewForm({
  code,
  authorityId,
  row,
  params,
  onSaved,
}: {
  code: string;
  authorityId: number;
  row: CitingRow;
  params: URLSearchParams;
  onSaved: (r: CitingRow | null) => void;
}) {
  const refresh = useRefreshTreatment(code, authorityId);
  const [treatment, setTreatment] = useState<Treatment | undefined>(row.review?.treatment);
  const [note, setNote] = useState(row.review?.note ?? "");
  const [done, setDone] = useState<"saved" | "cleared" | null>(null);

  const save = useMutation({
    mutationFn: () => saveCitingReview(code, authorityId, { citation: row.citation, treatment: treatment!, note: note.trim() }),
    onSuccess: (r) => {
      onSaved(r);
      setDone("saved");
      refresh();
    },
  });
  const clear = useMutation({
    mutationFn: () => clearCitingReview(code, authorityId, row.citation),
    onSuccess: () => {
      onSaved({ ...row, review: null });
      setTreatment(undefined);
      setNote("");
      setDone("cleared");
      refresh();
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!treatment) return;
    setDone(null);
    save.mutate();
  }

  const error = save.error ?? clear.error;
  return (
    <>
      <div className="au-detail-head">
        <div className="au-name mono">{row.citation}</div>
        <div className="muted">{[row.court || row.court_code, row.year].filter(Boolean).join(" · ")}</div>
        {(row.is_new || row.higher_or_same_court_appeal_hint) && (
          <div className="tr-marks">
            {row.is_new && <NewMark />}
            {row.higher_or_same_court_appeal_hint && <AppealMark />}
          </div>
        )}
        <div className="rs-doc-links">
          <Link to={search(params, { tdoc: row.citation })} className="rs-ext">
            <FileTextOutlined aria-hidden /> Read the decision
          </Link>
          {row.canlii_url && (
            <a href={row.canlii_url} target="_blank" rel="noopener noreferrer" title={row.canlii_url} className="rs-ext">
              <ExportOutlined aria-hidden /> Open on CanLII
            </a>
          )}
        </div>
      </div>
      {done && (
        <div className="rs-done" role="status">
          <CheckCircleOutlined aria-hidden /> <b>{done === "saved" ? "Saved" : "Cleared"}</b>
        </div>
      )}
      <PanelSection title="Treatment">
        {row.review && (
          <div className="au-sub">
            Recorded{row.review.reviewed_by ? ` by ${row.review.reviewed_by}` : ""}
            {row.review.reviewed_at && (
              <>
                {" "}
                on <span className="num">{day(row.review.reviewed_at)}</span>
              </>
            )}
          </div>
        )}
        <form className="u5-form" onSubmit={submit}>
          <Radio.Group
            className="tr-choices"
            aria-label="How this case treated the authority"
            value={treatment}
            onChange={(e) => setTreatment(e.target.value as Treatment)}
          >
            {TREATMENTS.map((t) => (
              <Radio key={t.value} value={t.value} className="tr-choice">
                <span className="u5-flag">
                  <span className={`dot ${t.dot}`} aria-hidden />
                  {t.label}
                </span>
                <span className="tr-def">{t.help}</span>
              </Radio>
            ))}
          </Radio.Group>
          <label className="au-paste-label" htmlFor="tr-note" style={{ marginTop: 12 }}>
            Note
          </label>
          <div className="au-sub">Shared across all cases — about the law, not this case's strategy</div>
          <Input.TextArea
            id="tr-note"
            autoSize={{ minRows: 2, maxRows: 8 }}
            maxLength={20000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="e.g. para 40: applied the test to an employment contract"
          />
          {error && <Alert type="error" showIcon title={researchError(error)} style={{ marginTop: 12 }} />}
          <div className="u5-form-actions" style={{ marginTop: 12 }}>
            <Button type="primary" htmlType="submit" loading={save.isPending} disabled={!treatment}>
              Save
            </Button>
            {row.review && (
              <Popconfirm
                title="Clear the recorded treatment?"
                description="Removes the treatment and note for every case."
                okText="Clear"
                onConfirm={() => clear.mutate()}
              >
                <Button loading={clear.isPending}>Clear</Button>
              </Popconfirm>
            )}
          </div>
        </form>
      </PanelSection>
    </>
  );
}
