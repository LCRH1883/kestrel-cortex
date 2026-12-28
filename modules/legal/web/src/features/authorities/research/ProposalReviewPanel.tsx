import { AiIcon, CheckCircleOutlined, CheckOutlined, CloseOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Popconfirm, Skeleton } from "antd";
import { useState, type FormEvent, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { authorityUrl } from "@caseorg/ui/links/urls";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { AiMark } from "@caseorg/core-web/features/ai/AiMark";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { SuggestionChecks } from "../../suggestions/SuggestionChecks";
// Also shown in the Inbox and the AI tab, where the Law screen has not loaded these.
import "@caseorg/core-web/features/chronology/chronology.css";
import "../authorities.css";
import "./research.css";
import { acceptProposal, pinpointLabel, rejectProposal, researchError, type Proposal } from "./types";
import { when, useSelected, StatusFlag } from "./proposalParts";

/** A block of AI-written text, labelled so it is never mistaken for the user's own words. */
export function AiWritten({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rs-ai-block">
      <h2 className="rs-ai-title">
        {title}
        <span className="rs-ai-tag">
          <AiIcon aria-hidden /> AI-written, check against the text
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
    <ItemHead label={<AiMark>AI model</AiMark>} meta="Case law" title={<i>{p.name || p.citation}</i>}>
      <div className="item-top-meta">
        <span className="mono">{p.citation}</span>
        {(p.court || p.date) && ` · ${[p.court, formatDate(p.date)].filter(Boolean).join(" · ")}`}
      </div>
    </ItemHead>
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
                <RefLink to={authorityUrl(code, p.authority_id)} title="Open the authority in Law">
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
                    <AiIcon aria-hidden /> AI-written, check against the text
                  </div>
                </div>
              ))}
              {target ? (
                <Checkbox
                  checked={attach}
                  disabled={kept.length === 0}
                  onChange={(e) => setAttach(e.target.checked)}
                  className="rs-gap-top"
                >
                  Pin kept pinpoints to {target}
                </Checkbox>
              ) : (
                <div className="au-ext-hint">The AI gave no claim or argument; kept pinpoints are saved without a use.</div>
              )}
            </>
          )}
        </PanelSection>
        <SuggestionChecks code={code} id={`law:${p.id}`} folding />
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
          <label className="au-paste-label rs-gap-top" htmlFor="rp-general">
            General notes, shared across all cases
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
            className="rs-gap-top"
          >
            Import a copy so I can pin paragraphs
          </Checkbox>
          {!existing && importCopy && (
            <div className="au-ext-hint">Adds the unofficial text to {code}'s evidence as a Markdown file.</div>
          )}
        </PanelSection>
        <div className="ai-decide">
          {accept.isError && <Alert type="error" showIcon title={researchError(accept.error)} />}
          {reject.isError && <Alert type="error" showIcon title={researchError(reject.error)} />}
          <div className="ai-decide-buttons">
            <Button type="primary" icon={<CheckOutlined aria-hidden />} htmlType="submit" loading={accept.isPending} disabled={busy}>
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
                  className="rs-reason"
                />
              }
              okText="Reject"
              okButtonProps={{ danger: true }}
              placement="topLeft"
              onConfirm={() => reject.mutate()}
            >
              <Button icon={<CloseOutlined aria-hidden />} loading={reject.isPending} disabled={busy}>
                Reject
              </Button>
            </Popconfirm>
          </div>
        </div>
      </form>
    </>
  );
}
