import { useCallback, useEffect, useRef, useState } from "react";
import { skipToken, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, Select } from "antd";
import { useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { useEvidenceAccessRefresh } from "@caseorg/core-web/features/evidence/useEvidenceAccessRefresh";
import { evidenceAccessKey } from "@caseorg/core-web/features/chats/cache";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { CloseOutlined } from "@caseorg/ui/icons";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { copyText } from "@caseorg/ui/menus/copy";
import { passageText } from "@caseorg/viewers/pdf/cite";
import { AcrossDocuments, PassageParts, type CombinedPassage, type Combination } from "./CombinedPassages";
import { LinkSettings } from "./LinkSettings";
import { LOOK_AGAIN_MS, MOST_LOOKS, NOT_READ, readingNote, readingState, shownResult } from "./readingTogether";

interface CopyOption {
  token: string;
  id: number;
  original_filename: string;
  received_from: string;
  received_on: string | null;
}

interface CopySelection {
  anchor_id: number;
  proposal_id: number;
  proposal_status: string;
}

const CLASSIFICATION = {
  supports: "Supports · verify",
  contradicts: "Contradicts · verify",
  context: "Context",
  ambiguous: "Ambiguous",
  unrelated: "Unrelated",
  insufficient: "Insufficient evidence",
} as const;

const PAIR_BASIS = {
  direct_text: "direct text",
  shared_proposition: "shared proposition",
} as const;

interface SourcePair {
  source_a_anchor_id: number;
  source_b_anchor_id: number;
  source_a_label: string;
  source_b_label: string;
  relationship: "supports" | "contradicts";
  basis: keyof typeof PAIR_BASIS;
  same_origin: boolean;
  doubt: string;
}

interface Result {
  comparison?: {
    supports: number[];
    contradicts: number[];
    opposed: boolean;
    origins: number;
    mixed_origins: number;
    source_pairs?: SourcePair[];
  } | null;
  combinations?: Combination[];
  reading_together?: boolean;
  fact_not_read?: boolean;
  next_cursor: string | null;
  identifiers: string[];
  text_match: boolean;
  phrase: string | null;
  coverage: { eligible_versions: number; searchable_versions: number; truncated: boolean };
  candidates: {
    anchor_id: number;
    label: string;
    version: number;
    reader_url: string;
    locator_label: string;
    received_on?: string;
    quote: string;
    /** A transcript's lines without the file's line numbers, to show instead of `quote`. */
    words?: string;
    status: string;
    direction: string | null;
    classification?: { direction: keyof typeof CLASSIFICATION; doubt: string };
    match_method?: "literal" | "lexical" | "semantic" | "hybrid" | "multi_passage";
    reason: string;
    alternatives: string[];
    proposal_id: number | null;
    proposal_status: string | null;
    copy_options?: CopyOption[];
    passages?: CombinedPassage[] | null;
    can_make_evidence_copy: boolean;
    acquisition_id: number | null;
  }[];
}

interface Props {
  code: string;
  claim: string;
  facts: { local_id: string; text: string; branch_label?: string }[];
  requiresFact?: boolean;
  onClose: () => void;
}

export function FindEvidence({ code, claim, facts, requiresFact, onClose }: Props) {
  const [availableBy, setAvailableBy] = useState("");
  const [phrase, setPhrase] = useState("");
  const { data: accessVersion } = useQuery({
    queryKey: evidenceAccessKey(code), queryFn: skipToken, initialData: 0, gcTime: 0,
  });
  const [viewVersion, setViewVersion] = useState(0);
  useEvidenceAccessRefresh(useCallback(() => setViewVersion((version) => version + 1), []));
  return <EvidenceSearch key={`${code}/${claim}/${accessVersion}/${viewVersion}`}
    code={code} claim={claim} facts={facts} requiresFact={requiresFact} onClose={onClose} phrase={phrase} setPhrase={setPhrase}
    availableBy={availableBy} setAvailableBy={setAvailableBy} />;
}

function EvidenceSearch({ code, claim, facts, requiresFact, onClose, phrase, setPhrase, availableBy, setAvailableBy }: Props & {
  phrase: string;
  setPhrase: (phrase: string) => void;
  availableBy: string;
  setAvailableBy: (date: string) => void;
}) {
  const [params, setParams] = useSearchParams();
  const [chosenCopies, setChosenCopies] = useState<Record<string, CopySelection>>({});
  const fact = params.get("link_fact") || "";
  const selected = facts.find((f) => f.local_id === fact);
  const canSearch = !!selected || (!fact && !requiresFact);
  const { message, modal } = App.useApp();
  const qc = useQueryClient();
  const confirmation = useRef<ReturnType<typeof modal.confirm> | null>(null);
  useEffect(() => () => confirmation.current?.destroy(), []);
  const review = `/c/${code}/suggestions?show=all&link_claim=${encodeURIComponent(claim)}`;
  const find = (selection: { fact: string; phrase: string; availableBy: string; cursor?: string }, signal?: AbortSignal) =>
    api<Result>(`proceedings/${code}/intelligence/find-evidence`, {
      method: "POST",
      cache: "no-store",
      signal,
      body: JSON.stringify({
        claim_local_id: claim,
        available_by: selection.availableBy || undefined,
        cursor: selection.cursor,
        proposition_local_id: selection.fact || undefined,
        phrase: selection.phrase.trim() || undefined,
      }),
    });
  const search = useMutation({
    gcTime: 0,
    mutationFn: (selection: { fact: string; phrase: string; availableBy: string; cursor?: string }) => find(selection),
    onSuccess: () => {
      setChosenCopies({});
      void qc.invalidateQueries({ queryKey: ["inbox-suggestions", code] });
    },
  });
  function createCopy(label: string, version: number, acquisitionId: number | null) {
    if (acquisitionId == null) return;
    confirmation.current = modal.confirm({
      title: `Create an evidence copy of ${label} v${version}?`,
      content: "The original stays in place. Check the passage in the copy before accepting any link.",
      okText: "Create evidence copy",
      onOk: async () => {
        try {
          const { markAsEvidence } = await import("../register/api");
          const copy = await markAsEvidence(code, label, version, acquisitionId);
          for (const key of ["evidence", "register-detail", "correspondence"]) {
            void qc.invalidateQueries({ queryKey: [key, code] });
          }
          message.success(`Evidence copy ${copy.label} is available. Search again once its reading is ready.`);
        } catch (error) {
          message.error(error instanceof Error ? error.message : "The evidence copy could not be created.");
        }
      },
    });
  }
  const chooseCopy = useMutation({
    gcTime: 0,
    mutationFn: (selection: { key: string; token: string }) =>
      api<CopySelection>(`proceedings/${code}/intelligence/find-evidence`, {
        method: "POST",
        cache: "no-store",
        body: JSON.stringify({ copy_selection: selection.token }),
      }),
    onSuccess: (copy, selection) => {
      setChosenCopies((previous) => ({ ...previous, [selection.key]: copy }));
      void qc.invalidateQueries({ queryKey: ["inbox-suggestions", code] });
    },
  });
  const first = search.variables?.fact === fact && search.variables.phrase === phrase
    && search.variables.availableBy === availableBy ? search.data : undefined;
  // The model reads in the background, so the same search is repeated quietly until it has finished.
  const againKey = ["find-evidence-again", code, claim, search.submittedAt, !!first];
  const again = useQuery({
    queryKey: againKey, enabled: !!first?.reading_together, initialData: first,
    gcTime: 0, retry: false, staleTime: Infinity, refetchOnWindowFocus: false, refetchOnReconnect: false,
    queryFn: ({ signal }) => find(search.variables!, signal),
    refetchInterval: ({ state }) => state.data?.reading_together && state.dataUpdateCount < MOST_LOOKS && !state.error
      ? LOOK_AGAIN_MS : false,
  });
  const copiesChosen = Object.keys(chosenCopies).length > 0;
  const looks = again.error ? MOST_LOOKS : again.dataUpdatedAt ? qc.getQueryState(againKey)?.dataUpdateCount ?? 0 : 0;
  const reading = readingNote(readingState(first, again.data, looks), copiesChosen);
  const result = shownResult(first, again.data, copiesChosen);
  const reference = result?.identifiers.find((id) => selected?.text.toLowerCase().includes(id.toLowerCase()));
  return (
    <section className="cl-find" aria-label="Find evidence">
      <form className="cl-line" onSubmit={(e) => {
        e.preventDefault();
        if (!search.isPending && canSearch) {
          setChosenCopies({});
          chooseCopy.reset();
          search.mutate({ fact, phrase, availableBy });
        }
      }}>
        <Select
          aria-label="Evidence target" size="small" className="cl-find-field" value={fact}
          options={[{ value: "", label: requiresFact ? "Select a fact" : "Whole allegation", disabled: requiresFact }, ...facts.map((f) => ({
            value: f.local_id, label: [f.branch_label, f.local_id, f.text].filter(Boolean).join(" · "),
          }))]}
          onChange={(value) => setParams((prev) => {
            const next = new URLSearchParams(prev);
            if (value) next.set("link_fact", value);
            else next.delete("link_fact");
            return next;
          })}
        />
        <Input size="small" className="cl-find-field" aria-label="Exact phrase"
          placeholder="Exact phrase (optional)" value={phrase} minLength={2} maxLength={160}
          onChange={(e) => setPhrase(e.target.value)} />
        <label className="cl-line">Available by
          <Input type="date" size="small" value={availableBy} onChange={(e) => setAvailableBy(e.target.value)} />
        </label>
        <Button size="small" htmlType="submit" loading={search.isPending} disabled={!canSearch}>
          Search
        </Button>
        <RefLink to={review}>Review links</RefLink>
        <span className="cl-acts">
          <Button size="small" type="text" icon={<CloseOutlined />} aria-label="Close Find evidence" onClick={onClose} />
        </span>
      </form>
      <p className="cl-note">
        {fact && !selected ? "This fact is unavailable. Choose a current target."
          : requiresFact && !selected ? (facts.length ? "Choose a fact from one pleading branch." : "No current fact can be matched to one pleading branch.")
          : availableBy ? "Current question, copies received in this case by the selected date. Unknown receipt dates are excluded. This search creates no proposals."
          : selected ? "Matches can create context suggestions. Review each link before accepting it."
          : "Search by reference or phrase. Select a fact to propose links."}
      </p>
      {selected && !availableBy && <div className="cl-row">
        <div className="cl-line">
          <RefLink to={`/c/${encodeURIComponent(code)}/search?mode=hybrid&kinds=evidence_passage&notes=0`}>
            Search words and meaning
          </RefLink>
          {reference && <Button size="small" onClick={() => void copyText(message, reference, "Reference")}>
            Copy reference {reference}
          </Button>}
        </div>
        <p className="cl-note">
          For research, try a reference or alternate wording. To look for adverse evidence, try a denial, a different date, or another person.
        </p>
      </div>}
      <LinkSettings code={code} />
      {search.error && <Alert type="error" message={search.error.message} />}
      {chooseCopy.error && <Alert type="error" message={chooseCopy.error.message} />}
      {result && <>
        <p role="status" className="cl-note">
          {!result.candidates.length && !result.identifiers.length && !result.phrase && !result.text_match ? "No reference found. Enter an exact phrase."
            : `${result.candidates.length} candidates · ${result.coverage.searchable_versions} of ${result.coverage.eligible_versions} versions searchable.`}
          {result.coverage.truncated && " Partial results."}
          {reading && ` ${reading}`}
          {result.fact_not_read && ` ${NOT_READ}`}
        </p>
        {result.comparison && <ComparePassages result={result} />}
        {result.candidates.map((row) => {
          const key = JSON.stringify([code, claim, fact, row.anchor_id]);
          const chosen = availableBy ? undefined : chosenCopies[key];
          const proposalId = chosen?.proposal_id ?? row.proposal_id;
          const proposalStatus = chosen?.proposal_status ?? row.proposal_status;
          return <article className="cl-row" key={row.anchor_id}>
            <div className="cl-line">
              <RefLink to={row.reader_url}>{row.label} v{row.version} · {row.locator_label}</RefLink>
              <span>{row.direction === "supports" || row.direction === "contradicts"
                ? CLASSIFICATION[row.direction]
                : !chosen && row.status === "ambiguous" && !row.classification ? "Ambiguous"
                : row.classification ? CLASSIFICATION[row.classification.direction] : "Context"}</span>
              {row.match_method === "lexical" && <span>Related wording</span>}
              {row.match_method === "semantic" && <span>Meaning match</span>}
              {row.match_method === "hybrid" && <span>Wording and meaning match</span>}
              {row.match_method === "multi_passage" && <span>{row.passages?.length ? "Read together by AI · check" : "Multi-passage context"}</span>}
              {row.received_on && <span>First documented receipt {formatDate(row.received_on)}</span>}
              {row.can_make_evidence_copy && row.acquisition_id != null && (
                <Button size="small" onClick={() => createCopy(row.label, row.version, row.acquisition_id)}>Create evidence copy</Button>
              )}
              {proposalId && <RefLink to={`${review}&sel=proposal:${proposalId}`}>
                Review link · {proposalStatus}
              </RefLink>}
            </div>
            {row.passages?.length ? <PassageParts passages={row.passages} />
              : <blockquote className="quote cl-q">{passageText(row)}</blockquote>}
            <div className="cl-note">
              {chosen ? "The proposal uses the selected evidence copy." : row.reason} {row.alternatives.join(" / ")}
            </div>
            {!proposalId && !!row.copy_options?.length && <Select
              size="small" aria-label={`Evidence copy for ${row.label} ${row.locator_label}`}
              placeholder="Choose a copy to propose a link"
              loading={chooseCopy.isPending && chooseCopy.variables?.key === key}
              disabled={chooseCopy.isPending || search.isPending}
              options={row.copy_options.map((copy) => ({
                value: copy.token,
                label: [copy.original_filename, copy.received_from, formatDate(copy.received_on), `Copy ${copy.id}`]
                  .filter(Boolean).join(" · "),
              }))}
              onChange={(token) => chooseCopy.mutate({ key, token })}
            />}
          </article>;
        })}
        {!!result.combinations?.length && <AcrossDocuments combinations={result.combinations} />}
        {result.next_cursor && <Button size="small" onClick={() => search.mutate({
          fact, phrase, availableBy, cursor: result.next_cursor ?? undefined,
        })}>Next matches</Button>}
      </>}
    </section>
  );
}

function ComparePassages({ result }: { result: Result }) {
  const comparison = result.comparison;
  if (!comparison) return null;
  const byAnchor = new Map(result.candidates.map((row) => [row.anchor_id, row]));
  const pairs = comparison.source_pairs ?? [];
  return <details className="cl-note" open={comparison.opposed}>
    <summary>{comparison.opposed ? "Conflicting passages" : "Compare passages"} · {comparison.origins} source {comparison.origins === 1 ? "origin" : "origins"} on this page</summary>
    <p>These are review leads. Identical files and reviewed common origins count once.
      Other sources may also be related. Check each quotation before deciding.</p>
    {!!comparison.mixed_origins && <p>Both directions occur within {comparison.mixed_origins} shared {comparison.mixed_origins === 1 ? "origin" : "origins"}.</p>}
    {pairs.length > 0 && <section aria-label="Source-to-source comparison">
      <strong>Source-to-source relationships</strong>
      <ul>
        {pairs.map((pair) => {
          const rowA = byAnchor.get(pair.source_a_anchor_id);
          const rowB = byAnchor.get(pair.source_b_anchor_id);
          return <li key={`${pair.source_a_anchor_id}-${pair.source_b_anchor_id}`}>
            {rowA ? <RefLink to={rowA.reader_url}>{pair.source_a_label}</RefLink> : pair.source_a_label}
            {" "}{pair.relationship}{" "}
            {rowB ? <RefLink to={rowB.reader_url}>{pair.source_b_label}</RefLink> : pair.source_b_label}
            {" "}({PAIR_BASIS[pair.basis]}){pair.same_origin ? " · same origin" : ""}
          </li>;
        })}
      </ul>
    </section>}
    {(["supports", "contradicts"] as const).map((direction) => comparison[direction].length > 0 &&
      <section key={direction} aria-label={CLASSIFICATION[direction]}>
        <strong>{CLASSIFICATION[direction]}</strong>
        {comparison[direction].map((id) => {
          const row = byAnchor.get(id);
          return row && <div key={id} className="cl-row">
            <RefLink to={row.reader_url}>{row.label} v{row.version} · {row.locator_label}</RefLink>
            <blockquote className="quote cl-q">{passageText(row)}</blockquote>
          </div>;
        })}
      </section>)}
  </details>;
}
