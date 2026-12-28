import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "antd";
import type { ReactNode } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { getSettings, setEnabled } from "../authorities/research/types";
import { sectionCount } from "./lawParts";
import { existingId, jurisdictionInfo, type ImportedInstrument } from "./api";

/*
 * Provincial legislation, law by law: what an import, refresh or upload said, and the case-law search (A2AJ) switch it
 * depends on. Only the law the user clicks is downloaded.
 */

const LEGISLATION_KEYS = ["legislation-instruments", "legislation-instrument", "legislation-section", "legislation-search", "legislation-context", "legislation-status"];

export const instrumentHref = (code: string, id: number, jur?: string) =>
  `/c/${code}/legislation?${new URLSearchParams({ ...(jur ? { jur } : {}), inst: String(id) })}`;

/** "ON Ontario" — the jurisdiction as code and name (the code is never shown alone). */
export function JurisdictionTag({ jur, nameToo = true }: { jur?: string | null; nameToo?: boolean }) {
  const j = jurisdictionInfo(jur);
  return (
    <span className="lg-jur" title={j.name}>
      <span className="mono lg-jur-code">{j.code}</span>
      {nameToo && <> {j.name}</>}
    </span>
  );
}

export type ImportOutcome =
  | { kind: "ok"; instrument: ImportedInstrument; refreshed?: boolean }
  | { kind: "exists"; id?: number; message: string }
  | { kind: "disabled"; message: string }
  | { kind: "error"; message: string };

/** Plain-language outcome of an import, refresh or upload failure. */
export function failureOutcome(e: unknown, what = "the law"): ImportOutcome {
  if (e instanceof ApiError) {
    if (e.status === 403 && e.data?.code === "research_disabled")
      return { kind: "disabled", message: "This needs case-law search (A2AJ), which is turned off." };
    if (e.status === 409 && ["stale_preview", "preview_required", "citation_conflict"].includes(String(e.data?.code)))
      return { kind: "error", message: e.message };
    if (e.status === 409) return { kind: "exists", id: existingId(e.data), message: e.message || "Already imported." };
    if (e.status === 502 || e.status === 504)
      return {
        kind: "error",
        message: `The source didn't answer properly (it may be busy or offline), so ${what} was not imported. ${e.message && e.message !== "Bad Gateway" ? e.message : "Try again later."}`,
      };
    if (e.status === 413) return { kind: "error", message: "The file is too large (the limit is 20 MB)." };
    return { kind: "error", message: e.message };
  }
  if (e instanceof TypeError) return { kind: "error", message: "Could not reach the app server. Check your connection and try again." };
  return { kind: "error", message: e instanceof Error ? e.message : String(e) };
}

export const outcomeText = (o: ImportOutcome) => ("message" in o ? o.message : "");

/** What the server said about how the law was imported; for A2AJ plain text, says so whatever the server wrote. */
function importNote(i: ImportedInstrument): string {
  const note = i.message || i.detail || "";
  if (i.structured === false && i.jurisdiction === "bc" && i.source === "a2aj" && !/a2aj/i.test(note))
    return "BC Laws was unavailable, so unofficial text from A2AJ was imported. Sections were split automatically.";
  if (i.structured === false && !/split/i.test(note))
    return `${note ? `${note} ` : ""}Sections were split automatically. Check them against the official text.`;
  return note;
}

/** The result line under an import: a shaped mark and words, with a link to the law. */
export function OutcomeLine({ code, outcome, onTurnOn }: { code: string; outcome: ImportOutcome; onTurnOn?: () => void }) {
  let mark: string;
  let body: ReactNode;
  switch (outcome.kind) {
    case "ok": {
      const i = outcome.instrument;
      const note = importNote(i);
      mark = i.structured === false ? "warn" : "ok";
      body = (
        <>
          {outcome.refreshed ? "Refreshed " : "Imported "}
          <RefLink to={instrumentHref(code, i.id, i.jurisdiction)}>{i.short_title || i.citation || i.code}</RefLink>
          {i.section_count ? ` (${sectionCount(i.section_count)})` : ""}.{note && <> {note}</>}
        </>
      );
      break;
    }
    case "exists":
      mark = "m-ring";
      body = (
        <>
          Already imported{outcome.id ? <>. <RefLink to={instrumentHref(code, outcome.id)}>Open it</RefLink></> : null}. To fetch it
          again, open it and choose “Refresh from source” under ⋯.
        </>
      );
      break;
    case "disabled":
      mark = "warn";
      body = (
        <>
          {outcome.message}{" "}
          {onTurnOn && (
            <Button size="small" type="link" className="lg-inline-btn" onClick={onTurnOn}>
              Turn on case-law search
            </Button>
          )}
        </>
      );
      break;
    default:
      mark = "error";
      body = <>Not imported: {outcome.message}</>;
  }
  return (
    <div className="lg-outcome" role="status" aria-live="polite">
      <span className={`dot ${mark}`} aria-hidden />
      <span>{body}</span>
    </div>
  );
}

export function useInvalidateLegislation() {
  const qc = useQueryClient();
  return () => {
    for (const k of LEGISLATION_KEYS) qc.invalidateQueries({ queryKey: [k] });
    qc.invalidateQueries({ queryKey: ["legislation-catalogue"] });
  };
}

/** Case-law search (A2AJ) settings, shared with Authorities › Find case law. */
export function useResearchSwitch() {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: ["research-settings"], queryFn: getSettings, staleTime: 60_000, retry: false });
  const toggle = useMutation({
    mutationFn: setEnabled,
    onSuccess: (s) => {
      qc.setQueryData(["research-settings"], s);
      qc.resetQueries({ queryKey: ["legislation-catalogue"] });
    },
  });
  return { settings, enabled: !!settings.data?.a2aj_enabled, turnOn: () => toggle.mutate(true), turning: toggle.isPending, toggleError: toggle.error };
}
