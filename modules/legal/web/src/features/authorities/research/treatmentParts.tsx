import { BellOutlined, CheckCircleOutlined, InfoCircleOutlined, RiseOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import type { AuthorityDetail } from "../types";
import "./research.css";
import { isDisabled, researchError } from "./types";
import {
  getTreatment,
  runTreatmentCheck,
  treatmentInfo,
  type Treatment,
  type TreatmentFilter,
  type TreatmentOut,
  type TreatmentQuery,
  type TreatmentSummary,
} from "./treatmentTypes";
import { formatDate } from "@caseorg/ui/time/zoneTime";

/*
 * Treatment check (Law, ?view=treatment&id=<authority>): the later cases citing a saved authority,
 * listed by A2AJ, and how each treated it, as recorded by the user. View state lives in the URL so Back/Forward work:
 *   tf  all|new|unreviewed|reviewed|appeal_hint (default all)   tc  court code   ty  from year   tp  page
 *   tsel  the selected citing case (citation)   tdoc  the citing case open in the reader (citation)
 *
 * Only "Check for citing cases" reaches A2AJ (it sends the citation and nothing else); the list itself comes from
 * the last stored check. Opening a citing case's text is a read through Find case law, also on a click.
 */

export type Update = (next: Record<string, string | undefined>, replace?: boolean) => void;

export const TREATMENT_KEYS = ["tf", "tc", "ty", "tp", "tsel", "tdoc"];

export const FILTERS: { value: TreatmentFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "new", label: "New" },
  { value: "unreviewed", label: "Unreviewed" },
  { value: "reviewed", label: "Reviewed" },
  { value: "appeal_hint", label: "Possible appeal" },
];

export function isTreatmentView(params: URLSearchParams) {
  return params.get("view") === "treatment";
}

export function readQuery(params: URLSearchParams): TreatmentQuery {
  const f = params.get("tf");
  return {
    filter: FILTERS.some((x) => x.value === f) ? (f as TreatmentFilter) : "all",
    court: params.get("tc") ?? "",
    year_from: params.get("ty") ?? "",
    page: Math.max(1, Number(params.get("tp")) || 1),
  };
}

export function useTreatment(code: string, authorityId: number, q: TreatmentQuery) {
  return useQuery({
    queryKey: ["treatment", code, authorityId, q],
    queryFn: () => getTreatment(code, authorityId, q),
    placeholderData: keepPreviousData,
    retry: false,
  });
}

/** The local calendar date (YYYY-MM-DD) of a server timestamp, so it matches dates kept as local days. */
export function day(iso: string | null) {
  if (!iso) return "";
  return formatDate(iso, iso.slice(0, 10));
}

/** Everything that shows treatment counts: the authority, the list, and the stored check. */
export function useRefreshTreatment(code: string, authorityId: number) {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ["treatment", code, authorityId] });
    qc.invalidateQueries({ queryKey: ["authority", code, authorityId] });
    qc.invalidateQueries({ queryKey: ["authorities", code] });
  };
}

export function search(params: URLSearchParams, next: Record<string, string | undefined>) {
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

export function NewMark() {
  return (
    <span className="tr-tag" title="Not in the previous check">
      <BellOutlined aria-hidden /> New
    </span>
  );
}

export function AppealMark() {
  return (
    <span className="tr-tag" title="A higher court cites this decision: it may be an appeal of it. Read it to check.">
      <RiseOutlined aria-hidden /> Possible appeal, check it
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

export function TreatmentCheckButton({ code, authority, primary }: { code: string; authority: AuthorityDetail; primary?: boolean }) {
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
            Sends only the citation <span className="mono">{cite}</span> to A2AJ, nothing from your case. You decide what
            each result means.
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
