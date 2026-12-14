import { ArrowLeftOutlined, CheckCircleOutlined, FileTextOutlined, RobotOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Popconfirm, Segmented, Skeleton } from "antd";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { argumentUrl, authorityUrl, claimUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { useMenuKit } from "../../claims/menuKit";
import { proposalItems } from "./researchMenus";
import { arrowNav } from "../listNav";
import "./research.css";
import { ResearchReader } from "./ResearchView";
import {
  acceptProposal,
  listProposals,
  pinpointLabel,
  proposalCount,
  rejectProposal,
  researchError,
  type Proposal,
  type ProposalFilter,
  type ProposalStatus,
} from "./types";

/*
 * "AI suggestions" (Arguments & law, ?view=proposals): authorities an AI agent proposed with propose_authority.
 * The AI never saves an authority itself; the user reviews each suggestion here and accepts or rejects it.
 * View state lives in the URL so Back/Forward work:
 *   pf  pending|accepted|rejected|all (default pending)   prop  the selected suggestion (id)   ptext=1  its text is open
 */

type Update = (next: Record<string, string | undefined>, replace?: boolean) => void;

const FILTERS: { value: ProposalFilter; label: string }[] = [
  { value: "pending", label: "To review" },
  { value: "accepted", label: "Accepted" },
  { value: "rejected", label: "Rejected" },
  { value: "all", label: "All" },
];

const STATUS: Record<ProposalStatus, { dot: string; word: string }> = {
  pending: { dot: "m-pending", word: "To review" },
  accepted: { dot: "ok", word: "Accepted" },
  rejected: { dot: "error", word: "Rejected" },
};

export function isProposalsView(params: URLSearchParams) {
  return params.get("view") === "proposals";
}

function readFilter(params: URLSearchParams): ProposalFilter {
  const f = params.get("pf");
  return f === "accepted" || f === "rejected" || f === "all" ? f : "pending";
}

const when = (iso: string | null) => (iso ? iso.slice(0, 16).replace("T", " ") : "");

function useCount(code: string) {
  return useQuery({
    queryKey: ["research-proposal-count", code],
    queryFn: () => proposalCount(code),
    staleTime: 30_000,
  });
}

function useProposals(code: string, filter: ProposalFilter, enabled = true) {
  return useQuery({
    queryKey: ["research-proposals", code, filter],
    queryFn: () => listProposals(code, filter),
    enabled,
  });
}

/** The selected suggestion: from the list on screen, else (e.g. just accepted, so gone from "To review") from "all". */
function useSelected(code: string, params: URLSearchParams) {
  const id = Number(params.get("prop")) || undefined;
  const filter = readFilter(params);
  const list = useProposals(code, filter);
  const inList = list.data?.results.find((p) => p.id === id);
  const all = useProposals(code, "all", !!id && !!list.data && !inList && filter !== "all");
  const proposal = inList ?? all.data?.results.find((p) => p.id === id);
  const pending = !!id && !proposal && (list.isPending || all.isFetching);
  return { id, proposal, pending };
}

function StatusFlag({ status }: { status: ProposalStatus }) {
  const s = STATUS[status];
  return (
    <span className="u5-flag">
      <span className={`dot ${s.dot}`} aria-hidden />
      {s.word}
    </span>
  );
}

function SavedMarker({
  code,
  existing,
  label = "Already saved",
}: {
  code: string;
  existing: { id: number; citation: string };
  label?: string;
}) {
  return (
    <RefLink
      to={authorityUrl(code, existing.id)}
      title={`Saved as ${existing.citation} — open the authority`}
      className="rs-saved"
    >
      <CheckCircleOutlined aria-hidden /> {label}
    </RefLink>
  );
}

/** What the suggestion is for: a claim (allegation) and/or an argument, as links. */
function ForLinks({ code, p }: { code: string; p: Proposal }) {
  if (!p.claim && !p.argument) return <span className="muted">no claim or argument given</span>;
  return (
    <>
      {p.claim && (
        <RefLink to={claimUrl(code, p.claim.local_id)} title={`Open ${p.claim.local_id}`}>
          <span className="mono">{p.claim.local_id}</span> · {p.claim.title}
        </RefLink>
      )}
      {p.claim && p.argument && " · "}
      {p.argument && (
        <RefLink to={argumentUrl(code, p.argument.id)} title="Open the argument">
          {p.argument.title}
        </RefLink>
      )}
    </>
  );
}

const aiName = (p: Proposal) => [p.provider_name, p.model_id].filter(Boolean).join(" / ") || "AI";

// ---------------------------------------------------------------- left: entry with the pending count

export function ProposalsEntry({ code, selected, onOpen }: { code: string; selected: boolean; onOpen: () => void }) {
  const count = useCount(code);
  const n = count.data?.pending ?? 0;
  return (
    <ListRow
      selected={selected}
      onClick={onOpen}
      title={
        <>
          <RobotOutlined aria-hidden style={{ marginRight: 6 }} />
          AI suggestions
        </>
      }
      meta={n ? undefined : "None to review"}
      trailing={
        n > 0 ? (
          <span className="rs-badge num" title={`${n} to review`} aria-label={`${n} to review`}>
            <span className="dot m-pending" aria-hidden />
            {n}
          </span>
        ) : undefined
      }
    />
  );
}

// ---------------------------------------------------------------- centre

export function ProposalsCentre({ code, params, update }: { code: string; params: URLSearchParams; update: Update }) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const filter = readFilter(params);
  const list = useProposals(code, filter);
  const sel = useSelected(code, params);
  const textOpen = params.get("ptext") === "1";

  if (sel.id) {
    const p = sel.proposal;
    return (
      <>
        <Toolbar>
          <Link to={`?${without(params, ["prop", "ptext"])}`} className="rs-back">
            <ArrowLeftOutlined aria-hidden /> AI suggestions
          </Link>
          <h1 className="au-title rs-title" title={p?.name || p?.citation || undefined}>
            <i>{p?.name || p?.citation || "Suggestion"}</i>
          </h1>
          <span className="u5-tb-fill" />
          {p && (
            <Button size="small" icon={<FileTextOutlined />} onClick={() => update({ ptext: textOpen ? undefined : "1" })}>
              {textOpen ? "Hide text" : "Open text"}
            </Button>
          )}
        </Toolbar>
        <div className="au-scroll">
          {sel.pending ? (
            <div style={{ padding: 16 }}>
              <Skeleton active />
            </div>
          ) : !p ? (
            <p className="u5-hint rs-pad">This suggestion was not found.</p>
          ) : (
            <>
              <ProposalDetail code={code} p={p} />
              {textOpen && (
                <>
                  <div className="au-head">Text</div>
                  <ResearchReader code={code} citation={p.citation} />
                </>
              )}
            </>
          )}
        </div>
      </>
    );
  }

  return (
    <>
      <Toolbar>
        <h1 className="au-title">AI suggestions</h1>
        <span className="muted u5-tb-fill">Authorities an AI proposed. Nothing is saved until you accept it.</span>
        <Segmented<ProposalFilter>
          size="small"
          aria-label="Show"
          value={filter}
          onChange={(v) => update({ pf: v === "pending" ? undefined : v }, true)}
          options={FILTERS}
        />
      </Toolbar>
      <div className="au-scroll">
        {list.isPending ? (
          <p className="u5-hint rs-pad">Loading…</p>
        ) : list.isError ? (
          <div className="rs-pad">
            <Alert type="error" showIcon title="Could not load AI suggestions" description={list.error.message} />
          </div>
        ) : (
          <>
            <div className="au-head">
              {FILTERS.find((f) => f.value === filter)?.label} <span className="num">{list.data.results.length}</span>
            </div>
            {list.data.results.length === 0 && (
              <p className="u5-hint rs-pad">
                {filter === "pending" ? "Nothing to review. When an AI proposes an authority, it shows here." : "None."}
              </p>
            )}
            {menu}
            <div onKeyDown={arrowNav} className="rs-list">
              {list.data.results.map((p) => (
                <ListRow
                  key={p.id}
                  {...bind(() =>
                    proposalItems(kit, code, p, {
                      onReview: () => update({ prop: String(p.id), ptext: undefined }),
                      go: navigate,
                    }),
                  )}
                  className="rs-row"
                  withLinks
                  onClick={() => update({ prop: String(p.id), ptext: undefined })}
                  title={<i title={p.name || p.citation}>{p.name || p.citation}</i>}
                  meta={<span className="mono">{p.citation}</span>}
                  trailing={
                    <span className="rs-row-flags">
                      {p.existing && <SavedMarker code={code} existing={p.existing} />}
                      <StatusFlag status={p.status} />
                    </span>
                  }
                  secondary={
                    <>
                      <span className="rs-line">
                        {[p.court, p.date].filter(Boolean).join(" · ")}
                        {(p.court || p.date) && " · "}
                        <RobotOutlined aria-hidden /> {aiName(p)} · <span className="num">{when(p.created_at)}</span>
                      </span>
                      <span className="rs-line">
                        For: <ForLinks code={code} p={p} />
                      </span>
                    </>
                  }
                />
              ))}
            </div>
          </>
        )}
      </div>
    </>
  );
}

function without(params: URLSearchParams, keys: string[]) {
  const s = new URLSearchParams(params);
  for (const k of keys) s.delete(k);
  return s.toString();
}

function ProposalDetail({ code, p }: { code: string; p: Proposal }) {
  return (
    <div className="rs-prop">
      <div className="rs-doc-head">
        <div className="rs-doc-name">{p.name || p.citation}</div>
        <div className="mono">{p.citation}</div>
        <div className="muted">
          {p.court}
          {p.date && (
            <>
              {p.court && " · "}Decided <span className="num">{p.date}</span>
            </>
          )}
        </div>
        <div className="rs-doc-links">
          {p.official_url && (
            <a href={p.official_url} target="_blank" rel="noopener noreferrer" title={p.official_url} className="rs-ext">
              Official source
            </a>
          )}
          {p.canlii_url && (
            <a href={p.canlii_url} target="_blank" rel="noopener noreferrer" title={p.canlii_url} className="rs-ext">
              Open on CanLII
            </a>
          )}
          {p.existing && <SavedMarker code={code} existing={p.existing} />}
        </div>
      </div>
      <PropertyList>
        <Prop label="Status">
          <StatusFlag status={p.status} />
          {p.decided_at && (
            <span className="muted">
              {" "}
              · <span className="num">{when(p.decided_at)}</span>
            </span>
          )}
        </Prop>
        {p.authority_id && (
          <Prop label="Authority">
            <RefLink to={authorityUrl(code, p.authority_id)} title="Open the saved authority">
              Open the authority
            </RefLink>
          </Prop>
        )}
        <Prop label="For">
          <ForLinks code={code} p={p} />
        </Prop>
        <Prop label="Suggested by">
          <RobotOutlined aria-hidden /> {aiName(p)}
        </Prop>
        <Prop label="When">
          <span className="num">{when(p.created_at)}</span>
        </Prop>
      </PropertyList>
      <AiWritten title="Why the AI suggests it">
        <div className="au-text">{p.why || <span className="muted">No reason given.</span>}</div>
      </AiWritten>
      <AiWritten title={`Suggested pinpoints (${p.suggested_pinpoints.length})`}>
        {p.suggested_pinpoints.length === 0 ? (
          <span className="muted">None suggested.</span>
        ) : (
          <ul className="rs-pins">
            {p.suggested_pinpoints.map((pin, i) => (
              <li key={i}>
                <span className="mono rs-pin-label">{pinpointLabel(pin)}</span> {pin.proposition}
              </li>
            ))}
          </ul>
        )}
      </AiWritten>
    </div>
  );
}

/** A block of AI-written text, labelled so it is never mistaken for the user's own words. */
function AiWritten({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rs-ai-block">
      <h2 className="rs-ai-title">
        {title}
        <span className="rs-ai-tag">
          <RobotOutlined aria-hidden /> AI-written — check against the text
        </span>
      </h2>
      {children}
    </section>
  );
}

// ---------------------------------------------------------------- right: Review

export function ProposalReviewPanel({ code, params }: { code: string; params: URLSearchParams }) {
  const sel = useSelected(code, params);
  if (!sel.id) return <p className="u5-hint">Select a suggestion to review it.</p>;
  if (sel.pending)
    return (
      <div className="u5-pad">
        <Skeleton active />
      </div>
    );
  if (!sel.proposal) return <p className="u5-hint">This suggestion was not found.</p>;
  return <ReviewForm key={sel.proposal.id} code={code} p={sel.proposal} />;
}

function ReviewForm({ code, p }: { code: string; p: Proposal }) {
  const qc = useQueryClient();
  const [kept, setKept] = useState<number[]>([]);
  const [attach, setAttach] = useState(true);
  const [caseNote, setCaseNote] = useState("");
  const [general, setGeneral] = useState("");
  const [importCopy, setImportCopy] = useState(true);
  const [reason, setReason] = useState("");
  const existing = p.existing;
  const target = p.argument ? `argument “${p.argument.title}”` : p.claim ? p.claim.local_id : null;

  function decided(next: Proposal) {
    qc.setQueriesData<{ results: Proposal[] }>({ queryKey: ["research-proposals", code] }, (old) =>
      old ? { results: old.results.map((x) => (x.id === next.id ? next : x)) } : old,
    );
    // Keep the decided suggestion on screen (it leaves "To review"): "all" holds it until the refetch lands.
    qc.setQueryData<{ results: Proposal[] }>(["research-proposals", code, "all"], (old) => (old ? old : { results: [next] }));
    qc.invalidateQueries({ queryKey: ["research-proposals", code] });
    qc.invalidateQueries({ queryKey: ["research-proposal-count", code] });
  }

  const accept = useMutation({
    mutationFn: () =>
      acceptProposal(code, p.id, {
        pinpoints: kept,
        case_note: caseNote.trim() || undefined,
        general_notes: existing ? undefined : general.trim() || undefined,
        import_copy: existing ? undefined : importCopy,
        attach: kept.length > 0 && !!target ? attach : false,
      }),
    onSuccess: (r) => {
      qc.setQueryData(["authority", code, r.authority.id], r.authority);
      qc.invalidateQueries({ queryKey: ["authorities", code] });
      qc.invalidateQueries({ queryKey: ["arguments", code] });
      decided(r.proposal);
    },
  });
  const reject = useMutation({
    mutationFn: () => rejectProposal(code, p.id, reason.trim()),
    onSuccess: (r) => decided(r.proposal),
  });

  const head = (
    <div className="au-detail-head">
      <div className="au-name">{p.name || p.citation}</div>
      <div className="mono muted">{p.citation}</div>
      {(p.court || p.date) && (
        <div className="muted" style={{ fontSize: 12 }}>
          {[p.court, p.date].filter(Boolean).join(" · ")}
        </div>
      )}
    </div>
  );

  if (p.status !== "pending") {
    return (
      <>
        {head}
        <div className="rs-done" role="status">
          <span>
            <StatusFlag status={p.status} />
            {p.decided_at && (
              <span className="muted">
                {" "}
                · <span className="num">{when(p.decided_at)}</span>
              </span>
            )}
            {p.authority_id && (
              <>
                <br />
                <RefLink to={authorityUrl(code, p.authority_id)} title="Open the authority in Arguments & law">
                  Open <i>{accept.data?.authority.style_of_cause ?? (p.name || p.citation)}</i>
                </RefLink>
              </>
            )}
            {accept.data && (
              <>
                <br />
                <span className="muted">
                  Kept <span className="num">{kept.length}</span> pinpoint
                  {kept.length === 1 ? "" : "s"}
                  {kept.length > 0 && target && attach ? `, pinned to ${target}` : ""}.
                </span>
              </>
            )}
          </span>
        </div>
      </>
    );
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    accept.mutate();
  }

  const busy = accept.isPending || reject.isPending;
  return (
    <>
      {head}
      <form className="u5-form rs-save" onSubmit={submit}>
        <PanelSection title="Suggested pinpoints" count={p.suggested_pinpoints.length}>
          {p.suggested_pinpoints.length === 0 ? (
            <span className="muted">None suggested.</span>
          ) : (
            <>
              <div className="au-sub">Tick the ones to keep. None are kept unless you tick them.</div>
              {p.suggested_pinpoints.map((pin, i) => (
                <div key={i} className="rs-keep">
                  <Checkbox
                    checked={kept.includes(i)}
                    onChange={(e) =>
                      setKept((k) => (e.target.checked ? [...k, i].sort((a, b) => a - b) : k.filter((x) => x !== i)))
                    }
                  >
                    <span className="mono">{pinpointLabel(pin)}</span> {pin.proposition}
                  </Checkbox>
                  <div className="rs-ai-tag rs-keep-tag">
                    <RobotOutlined aria-hidden /> AI-written — check against the text
                  </div>
                </div>
              ))}
              {target ? (
                <Checkbox
                  checked={attach}
                  disabled={kept.length === 0}
                  onChange={(e) => setAttach(e.target.checked)}
                  style={{ marginTop: 8 }}
                >
                  Pin kept pinpoints to {target}
                </Checkbox>
              ) : (
                <div className="au-ext-hint">The AI gave no claim or argument; kept pinpoints are saved without a use.</div>
              )}
            </>
          )}
        </PanelSection>
        <PanelSection title="Save to authorities">
          {existing && (
            <p className="rs-existing">
              <CheckCircleOutlined aria-hidden /> Already saved as{" "}
              <RefLink to={authorityUrl(code, existing.id)} title="Open the authority">
                <span className="mono">{existing.citation}</span>
              </RefLink>
              . Accepting adds the kept pinpoints and the case note to it.
            </p>
          )}
          <label className="au-paste-label" htmlFor="rp-case-note">
            Notes for this case
          </label>
          <div className="au-sub">
            Only visible in <span className="mono">{code}</span>
          </div>
          <Input.TextArea
            id="rp-case-note"
            autoSize={{ minRows: 3, maxRows: 10 }}
            maxLength={20000}
            value={caseNote}
            onChange={(e) => setCaseNote(e.target.value)}
            placeholder={`Why this decision matters in ${code}`}
          />
          <label className="au-paste-label" htmlFor="rp-general" style={{ marginTop: 12 }}>
            General notes — shared across all cases
          </label>
          <Input.TextArea
            id="rp-general"
            autoSize={{ minRows: 2, maxRows: 8 }}
            maxLength={20000}
            value={general}
            disabled={!!existing}
            onChange={(e) => setGeneral(e.target.value)}
            placeholder={existing ? "Edit general notes on the saved authority" : "What the decision stands for"}
          />
          <Checkbox
            checked={existing ? false : importCopy}
            disabled={!!existing}
            onChange={(e) => setImportCopy(e.target.checked)}
            style={{ marginTop: 12 }}
          >
            Import a copy so I can pin paragraphs
          </Checkbox>
          {!existing && importCopy && (
            <div className="au-ext-hint">Adds the unofficial text to {code}'s evidence as a Markdown file.</div>
          )}
          {accept.isError && <Alert type="error" showIcon title={researchError(accept.error)} style={{ marginTop: 12 }} />}
          {reject.isError && <Alert type="error" showIcon title={researchError(reject.error)} style={{ marginTop: 12 }} />}
          <div className="u5-form-actions" style={{ marginTop: 12 }}>
            <Button type="primary" htmlType="submit" loading={accept.isPending} disabled={busy}>
              Accept
            </Button>
            <Popconfirm
              title="Reject this suggestion?"
              description={
                <Input.TextArea
                  aria-label="Reason (optional)"
                  placeholder="Reason (optional)"
                  autoSize={{ minRows: 2, maxRows: 6 }}
                  maxLength={2000}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  style={{ width: 260 }}
                />
              }
              okText="Reject"
              okButtonProps={{ danger: true }}
              placement="topLeft"
              onConfirm={() => reject.mutate()}
            >
              <Button loading={reject.isPending} disabled={busy}>
                Reject
              </Button>
            </Popconfirm>
          </div>
        </PanelSection>
      </form>
    </>
  );
}
