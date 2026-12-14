import { FileSearchOutlined, LinkOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Alert, Button, Input, Segmented, Select, Skeleton } from "antd";
import { useEffect, useId, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import { destinationWords, errorText, FIELD_CHOICES, sgApi, sgKeys } from "./api";
import { CitationState } from "./CitationState";
import { FactChronologyActions } from "./FactChronologyActions";
import { factChronologyKey } from "../timeline/factRows";
import { InferenceRefsEditor, initialRefs, refsChanged, type InferenceRefs } from "./InferenceRefsEditor";
import type { ReviewAction, SuggestionCitation, SuggestionDetail } from "./types";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

const ROLE_LABEL: Record<SuggestionCitation["role"], string> = {
  supports: "Supports",
  challenges: "Challenges",
  describes: "Describes",
  context: "Context",
};
const ROLE_DOT: Record<SuggestionCitation["role"], string> = {
  supports: "d-supports",
  challenges: "d-contradicts",
  describes: "d-original",
  context: "d-context",
};

export const ACCEPT_STATEMENT =
  "Accepting adds this to your private working analysis. It is not a finding and does not change who may see anything.";

/** Right panel "Details": what accepting would add, the cited passages, provenance, history and the review actions. */
export function SuggestionPane({ code, localId, onOpenSource }: { code: string; localId: string | null; onOpenSource: () => void }) {
  const detail = useQuery({
    queryKey: sgKeys.detail(code, localId ?? ""),
    queryFn: () => sgApi.detail(code, localId!),
    enabled: !!localId,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 1,
  });

  if (!localId) {
    return (
      <div className="an-pad sg-pane">
        <p className="an-none">Select a suggestion to see what accepting it would add, the passages it cites and its history.</p>
      </div>
    );
  }
  if (detail.isPending) return <Skeleton active style={{ padding: 12 }} />;
  if (detail.isError) return <Alert type="error" showIcon banner title={errorText(detail.error, "suggestion")} />;
  const s = detail.data;
  return (
    <div className="sg-pane" data-suggestion={s.local_id}>
      <PanelSection title="Suggestion">
        <div className="an-pad">
          <div className="an-title">
            <span className="id">{s.local_id}</span> · {s.kind_label}
          </div>
          <p className="sg-title">{s.title}</p>
          <PropertyList labelWidth={92}>
            <Prop label="Status">
              <span className={`sg-status sg-status-${s.status}`}>{s.status_label}</span>
              {s.edited && <span className="cl-meta"> · edited before review</span>}
            </Prop>
            <Prop label="Citations">
              <CitationState s={s} />
            </Prop>
            <Prop label="Origin">{s.origin_label}</Prop>
          </PropertyList>
        </div>
      </PanelSection>

      <PanelSection title={s.accepted ? "What was added" : "What accepting would add"}>
        <div className="an-pad">
          {s.preview.length === 0 ? (
            <p className="an-none">No preview.</p>
          ) : (
            <PropertyList labelWidth={112}>
              {s.preview.map((row, i) => (
                <Prop key={i} label={row.label}>
                  {row.href ? <RefLink to={row.href}>{row.value}</RefLink> : row.value}
                </Prop>
              ))}
            </PropertyList>
          )}
        </div>
      </PanelSection>

      {s.fact && <PanelSection title="Extracted wording · not verified">
        <div className="an-pad">
          <PropertyList labelWidth={112}>
            <Prop label="Reading">{s.fact.stance}</Prop>
            {s.fact.message_date && <Prop label="Message timestamp">
              <bdi>{s.fact.message_date.written}</bdi>
              {s.fact.message_date.timezone_status && s.fact.message_date.timezone_status !== "ok" &&
                <span className="cl-meta"> · time zone or precision uncertain</span>}
            </Prop>}
            {Object.entries(s.fact.fields).map(([field, text]) => (
              <Prop key={field} label={field === "date" ? "Stated date" : label(field)}><bdi>{text}</bdi></Prop>
            ))}
          </PropertyList>
        </div>
      </PanelSection>}
      {s.kind === "proposition" && s.status === "proposed" && s.fact?.kind === "reported_event" &&
        s.fact.stance === "reported" && <FactChronologyActions key={s.local_id} code={code} s={s} />}

      {(s.rationale || s.unresolved_questions.length > 0) && (
        <PanelSection title="Rationale">
          <div className="an-pad">
            {s.rationale ? <p className="sg-text">{s.rationale}</p> : <p className="an-none">No rationale given.</p>}
            {s.unresolved_questions.length > 0 && (
              <>
                <div className="sg-sub">Unresolved questions</div>
                <ul className="sg-questions">
                  {s.unresolved_questions.map((q, i) => (
                    <li key={i}>{q}</li>
                  ))}
                </ul>
              </>
            )}
          </div>
        </PanelSection>
      )}

      <PanelSection title="Cited passages" count={s.citations.length}>
        {s.citations.length === 0 ? (
          <p className="an-pad an-none">No passages cited.</p>
        ) : (
          <ol className="sg-citations">
            {s.citations.map((c) => (
              <CitationRow key={c.id} c={c} onOpenSource={onOpenSource} />
            ))}
          </ol>
        )}
      </PanelSection>

      {s.problems.length > 0 && (
        <PanelSection title="Problems" count={s.problems.length}>
          <ul className="sg-problems" aria-label="Problems with this suggestion">
            {s.problems.map((p, i) => (
              <li key={i}>
                <span className="dot m-warn" aria-hidden /> {p.message}
              </li>
            ))}
          </ul>
        </PanelSection>
      )}

      <PanelSection title="Review">
        <ReviewSection key={`${s.local_id}:${s.revision}:${s.status}`} code={code} s={s} />
      </PanelSection>

      <PanelSection title="Provenance" defaultOpen={false}>
        <div className="an-pad">
          <PropertyList labelWidth={112}>
            <Prop label="Origin">{s.origin_label}</Prop>
            {s.provenance.rule && <Prop label="Rule">{s.provenance.rule}</Prop>}
            {s.provenance.provider_name && <Prop label="Provider">{s.provenance.provider_name}</Prop>}
            {s.provenance.model_id && <Prop label="Model">{s.provenance.model_id}</Prop>}
            {s.provenance.run_id && <Prop label="Run">{s.provenance.run_id}</Prop>}
            {s.origin === "ai" && <Prop label="Destination">{destinationWords(s.provenance.destination)}</Prop>}
            <Prop label="Created">{fmt(s.created_at)}</Prop>
            {s.provenance.idempotency_key && (
              <Prop label="Key">
                <code className="sg-key">{s.provenance.idempotency_key}</code>
              </Prop>
            )}
          </PropertyList>
        </div>
      </PanelSection>

      <PanelSection title="History" count={s.reviews.length}>
        {s.reviews.length === 0 ? (
          <p className="an-pad an-none">Not reviewed yet.</p>
        ) : (
          <ol className="sg-history">
            {s.reviews.map((r, i) => (
              <li key={i}>
                <div>
                  <strong>{r.reviewer}</strong> · {statusWord(r.from_status)} → {statusWord(r.to_status)}
                  <span className="cl-meta"> · {fmt(r.created_at)}</span>
                </div>
                {r.note && <div className="sg-note">“{r.note}”</div>}
                {Object.keys(r.changes ?? {}).length > 0 && (
                  <div className="cl-meta">
                    {r.from_status === r.to_status ? "Changed" : "Changed before accepting"}: {Object.keys(r.changes).join(", ")}
                  </div>
                )}
              </li>
            ))}
          </ol>
        )}
      </PanelSection>
    </div>
  );
}

function CitationRow({ c, onOpenSource }: { c: SuggestionCitation; onOpenSource: () => void }) {
  const src = useSourceParams();
  const where =
    c.page_start == null ? "" : c.page_end && c.page_end !== c.page_start ? `pp. ${c.page_start}–${c.page_end}` : `p. ${c.page_start}`;
  const isOpen = !!c.anchor_id && src.anchor === c.anchor_id;
  return (
    <li className={`sg-cite${c.resolved ? "" : " sg-cite-bad"}`}>
      <div className="sg-cite-head">
        <span className={`dot ${ROLE_DOT[c.role]}`} aria-hidden />
        <span className="sg-role">{ROLE_LABEL[c.role]}</span>
        {c.resolved && c.item_label ? (
          <span>
            <span className="id">{c.item_label}</span>
            {c.version ? <span className="cl-meta"> v{c.version}</span> : null}
            {where && <span className="cl-meta"> · {where}</span>}
          </span>
        ) : (
          <code className="sg-ref">{c.reference}</code>
        )}
      </div>
      {c.resolved ? (
        <>
          {c.quote && <blockquote className="sg-quote">{c.quote}</blockquote>}
          {c.item_label && c.version && (
            <Button
              size="small"
              type="link"
              className="sg-open"
              icon={<FileSearchOutlined aria-hidden />}
              aria-pressed={isOpen}
              onClick={() => {
                src.open({ label: c.item_label!, v: c.version!, page: c.page_start ?? 1, anchor: c.anchor_id ?? undefined });
                onOpenSource();
              }}
            >
              {isOpen ? "Passage open" : "Open passage"}
            </Button>
          )}
        </>
      ) : (
        <p className="sg-cite-problem">
          <span className="dot m-warn" aria-hidden /> Not resolved: {c.problem || "this reference is not available to this proceeding."}
        </p>
      )}
    </li>
  );
}

type NoteAction = "reject" | "needs_sources" | "unresolved";
const NOTE_ACTIONS: { value: NoteAction; label: string; button: string; hint: string }[] = [
  { value: "reject", label: "Reject", button: "Reject", hint: "Nothing is added. The suggestion and your note are kept." },
  {
    value: "needs_sources",
    label: "More sources",
    button: "Request more sources",
    hint: "Sets it aside until more sources are found. Nothing is added.",
  },
  { value: "unresolved", label: "Unresolved", button: "Leave unresolved", hint: "Keeps it without a decision. Nothing is added." },
];

function ReviewSection({ code, s }: { code: string; s: SuggestionDetail }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [mode, setMode] = useState<"decide" | "edit">("decide");
  const [noteAction, setNoteAction] = useState<NoteAction>("reject");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const ids = { note: useId(), err: useId() };

  useEffect(() => setError(null), [noteAction, mode]);

  function refresh(next?: SuggestionDetail) {
    if (next) qc.setQueryData(sgKeys.detail(code, s.local_id), next);
    qc.invalidateQueries({ queryKey: sgKeys.all(code) });
    if (s.fact) void qc.invalidateQueries({ queryKey: factChronologyKey(code) });
  }
  function onFail(e: Error) {
    if (e instanceof ApiError && e.status === 409 && e.data?.code === "stale_revision") {
      message.info("This suggestion changed elsewhere. The latest version is shown; review it again.");
      refresh();
      return;
    }
    // invalid_transition / read_only: show the reason and reload, so the actions match the current status.
    if (e instanceof ApiError && e.status === 409) refresh();
    setError(errorText(e, "suggestion"));
  }

  const review = useMutation({
    mutationFn: (body: { action: ReviewAction; note?: string; edits?: Record<string, unknown> }) =>
      sgApi.review(code, s.local_id, { revision: s.revision, ...body }),
    onSuccess: (next, body) => {
      refresh(next);
      if (body.action === "accept") {
        qc.invalidateQueries({ queryKey: ["graph", code] });
        qc.invalidateQueries({ queryKey: sgKeys.terms(code) });
      }
      message.success(
        body.action === "accept"
          ? `Accepted ${s.local_id}: added to the working analysis.`
          : body.action === "reopen"
            ? `${s.local_id} is proposed again, waiting for review.`
            : `${s.local_id}: ${next.status_label.toLowerCase()}.`,
      );
    },
    onError: onFail,
  });

  if (s.accepted) {
    return (
      <div className="an-pad">
        <p className="sg-done">
          <span className="dot m-ok" aria-hidden /> Accepted. Added to the private working analysis as{" "}
          <RefLink to={s.accepted.href}>
            <LinkOutlined aria-hidden /> {s.accepted.label}
          </RefLink>
          .
        </p>
        <p className="an-note">
          An accepted suggestion is read-only. The new record keeps its normal review state (for example, a relation stays
          “proposed” until you review it on the map). Change or remove it where it lives.
        </p>
      </div>
    );
  }

  if (s.status === "rejected") {
    return (
      <div className="an-pad">
        <p className="sg-text">Rejected: nothing was added.</p>
        {error && (
          <p className="sg-error" role="alert">
            {error}
          </p>
        )}
        <div className="an-actions">
          <Button size="small" loading={review.isPending} onClick={() => review.mutate({ action: "reopen" })}>
            Reopen
          </Button>
          <span className="cl-meta">Returns it to “proposed”, waiting for review.</span>
        </div>
      </div>
    );
  }

  const blocked = !s.citations_ok || s.problems.length > 0;

  const proposed = s.status === "proposed";
  // Decisions open from here: from proposed all three; from a set-aside status, the other two (not itself).
  const noteActions = NOTE_ACTIONS.filter((a) => a.value !== s.status);
  const current = noteActions.find((a) => a.value === noteAction) ?? noteActions[0];

  if (mode === "edit") {
    return <EditForm code={code} s={s} canAccept={proposed} onDone={() => setMode("decide")} onFail={onFail} error={error} />;
  }

  if (!proposed) {
    return (
      <div className="an-form sg-review">
        <p className="sg-text">
          {s.status === "needs_sources"
            ? "Set aside until more sources are found. Nothing was added."
            : "Left unresolved. Nothing was added."}
        </p>
        <div className="an-actions">
          <Button size="small" loading={review.isPending && review.variables?.action === "reopen"} onClick={() => review.mutate({ action: "reopen" })}>
            Reopen
          </Button>
          <Button size="small" onClick={() => setMode("edit")}>
            Edit
          </Button>
          <span className="cl-meta">Reopen returns it to “proposed” so it can be accepted.</span>
        </div>
        {error && (
          <p className="sg-error" id={ids.err} role="alert">
            {error}
          </p>
        )}
        <div className="sg-divider" />
        {noteForm()}
      </div>
    );
  }

  function noteForm() {
    return (
      <>
        <Segmented
          size="small"
          aria-label="Other decisions"
          value={current.value}
          onChange={(v) => setNoteAction(v as NoteAction)}
          options={noteActions.map((a) => ({ value: a.value, label: a.label }))}
        />
        <p className="an-note">{current.hint}</p>
        <label className="sg-field">
          <span id={ids.note}>Note (required)</span>
          <Input.TextArea
            rows={2}
            aria-labelledby={ids.note}
            aria-required
            value={note}
            maxLength={2000}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Explain your decision"
          />
        </label>
        <div className="an-actions">
          <Button
            size="small"
            loading={review.isPending && review.variables?.action === current.value}
            onClick={() => {
              if (!note.trim()) {
                setError("Add a note: say why, so the decision can be understood later.");
                return;
              }
              setError(null);
              review.mutate({ action: current.value, note: note.trim() });
            }}
          >
            {current.button}
          </Button>
        </div>
      </>
    );
  }

  return (
    <div className="an-form sg-review">
      <p className="sg-statement">{ACCEPT_STATEMENT}</p>
      {blocked && (
        <p className="sg-blocked" id={`${ids.err}-blocked`}>
          <span className="dot m-warn" aria-hidden /> This cannot be accepted while it has problems (see Problems above).
          Edit it (for example, correct or remove a citation), request more sources, leave it unresolved or reject it.
        </p>
      )}
      <div className="an-actions">
        <Button
          size="small"
          type={blocked ? "default" : "primary"}
          loading={review.isPending && review.variables?.action === "accept"}
          aria-describedby={blocked ? `${ids.err}-blocked` : undefined}
          onClick={() => {
            setError(null);
            review.mutate({ action: "accept" });
          }}
        >
          Accept
        </Button>
        <Button size="small" onClick={() => setMode("edit")}>
          Edit then accept
        </Button>
      </div>
      {error && (
        <p className="sg-error" id={ids.err} role="alert">
          {error}
        </p>
      )}
      <div className="sg-divider" />
      {noteForm()}
    </div>
  );
}

type CiteRow = { ref: string; role: SuggestionCitation["role"] };
const ROLE_OPTIONS = (Object.keys(ROLE_LABEL) as SuggestionCitation["role"][]).map((r) => ({ value: r, label: ROLE_LABEL[r] }));

/**
 * Rationale, the editable payload fields as simple inputs (objects as JSON) and the citations (opaque references such
 * as anchor:52, which the server re-checks). Save, or — while proposed — accept with the changes.
 */
function EditForm({
  code,
  s,
  canAccept,
  onDone,
  onFail,
  error,
}: {
  code: string;
  s: SuggestionDetail;
  canAccept: boolean;
  onDone: () => void;
  onFail: (e: Error) => void;
  error: string | null;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const fields = s.editable_fields.filter((f) => f !== "rationale");
  const initial = Object.fromEntries(fields.map((f) => [f, toText(s.payload[f])]));
  const initialCites: CiteRow[] = s.citations.map((c) => ({ ref: c.reference, role: c.role }));
  const [values, setValues] = useState<Record<string, string>>(initial);
  const [rationale, setRationale] = useState(s.rationale);
  const [cites, setCites] = useState<CiteRow[]>(initialCites);
  const isStep = s.kind === "inference";
  const [refs, setRefs] = useState<InferenceRefs>(() => initialRefs(s));
  const [localError, setLocalError] = useState<string | null>(null);
  const baseId = useId();

  function changedPayload(): Record<string, unknown> | null {
    const out: Record<string, unknown> = {};
    for (const f of fields) {
      if (values[f] === initial[f]) continue;
      const orig = s.payload[f];
      if (orig !== null && typeof orig === "object") {
        try {
          out[f] = JSON.parse(values[f]);
        } catch {
          setLocalError(`“${label(f)}” is not valid: keep the same structure as before.`);
          return null;
        }
      } else if (typeof orig === "number") {
        const n = Number(values[f]);
        if (Number.isNaN(n)) {
          setLocalError(`“${label(f)}” must be a number.`);
          return null;
        }
        out[f] = n;
      } else {
        out[f] = values[f];
      }
    }
    return out;
  }

  const save = useMutation({
    mutationFn: async ({ accept }: { accept: boolean }): Promise<{ next: SuggestionDetail; accepted: boolean }> => {
      const changes = changedPayload();
      if (!changes) throw new Error("__local__");
      const cleaned = cites.map((c) => ({ ref: c.ref.trim(), role: c.role })).filter((c) => c.ref);
      const citesChanged = JSON.stringify(cleaned) !== JSON.stringify(initialCites);
      const rationaleChanged = rationale !== s.rationale;
      // Repointed references are not accept edits: they are stored with PATCH (revision checked) like citations.
      const refsEdited = isStep && refsChanged(refs, initialRefs(s));
      if (refsEdited) Object.assign(changes, { conclusion: refs.conclusion, groups: refs.groups });
      const editsOnly =
        accept && !citesChanged && !refsEdited && (!rationaleChanged || s.editable_fields.includes("rationale"));
      if (editsOnly) {
        const edits = { ...changes, ...(rationaleChanged ? { rationale } : {}) };
        const next = await sgApi.review(code, s.local_id, {
          revision: s.revision,
          action: "accept",
          ...(Object.keys(edits).length ? { edits } : {}),
        });
        return { next, accepted: true };
      }
      // Citations (or a rationale that is not an accept edit): store everything with PATCH; the server re-checks.
      const patched = await sgApi.patch(code, s.local_id, {
        revision: s.revision,
        ...(rationaleChanged ? { rationale } : {}),
        ...(Object.keys(changes).length ? { payload: { ...s.payload, ...changes } } : {}),
        ...(citesChanged ? { citations: cleaned } : {}),
      });
      if (!accept || !patched.citations_ok || patched.problems.length > 0) return { next: patched, accepted: false };
      const next = await sgApi.review(code, s.local_id, { revision: patched.revision, action: "accept" });
      return { next, accepted: true };
    },
    onSuccess: ({ next, accepted }, { accept }) => {
      qc.setQueryData(sgKeys.detail(code, s.local_id), next);
      qc.invalidateQueries({ queryKey: sgKeys.all(code) });
      if (s.fact) void qc.invalidateQueries({ queryKey: factChronologyKey(code) });
      if (accepted) {
        qc.invalidateQueries({ queryKey: ["graph", code] });
        message.success(`Accepted ${s.local_id} with your changes.`);
      } else if (accept) {
        message.warning(`Saved ${s.local_id}, but it still has problems, so it was not accepted.`);
      } else {
        message.success(`Saved changes to ${s.local_id}.`);
      }
      onDone();
    },
    onError: (e: Error) => {
      if (e.message === "__local__") return;
      onFail(e);
    },
  });

  return (
    <div className="an-form sg-review" role="form" aria-label={`Edit ${s.local_id}`}>
      <p className="an-note">
        Change the wording{isStep ? ", the records it refers to" : ""}{s.provenance.rule === "fact-spans-v1" ? "" : " or the cited references"}
        {canAccept ? " before accepting" : ""}. The server checks the cited passage again when you save.
      </p>
      <label className="sg-field">
        <span>Rationale</span>
        <Input.TextArea rows={3} aria-label="Rationale" value={rationale} maxLength={4000} onChange={(e) => setRationale(e.target.value)} />
      </label>
      {fields.map((f, i) => {
        const obj = s.payload[f] !== null && typeof s.payload[f] === "object";
        const id = `${baseId}-${i}`;
        return (
          <label key={f} className="sg-field">
            <span id={id}>{label(f)}</span>
            {FIELD_CHOICES[f] ? (
              <Select
                size="small"
                aria-labelledby={id}
                value={values[f] || undefined}
                onChange={(v: string) => setValues((x) => ({ ...x, [f]: v }))}
                options={FIELD_CHOICES[f]}
              />
            ) : obj || values[f].length > 80 ? (
              <Input.TextArea
                rows={obj ? 4 : 3}
                aria-labelledby={id}
                className={obj ? "sg-json" : undefined}
                value={values[f]}
                onChange={(e) => setValues((v) => ({ ...v, [f]: e.target.value }))}
              />
            ) : (
              <Input size="small" aria-labelledby={id} value={values[f]} onChange={(e) => setValues((v) => ({ ...v, [f]: e.target.value }))} />
            )}
          </label>
        );
      })}
      {isStep && <InferenceRefsEditor code={code} s={s} value={refs} onChange={setRefs} />}
      {s.provenance.rule !== "fact-spans-v1" && <fieldset className="sg-cite-edit">
        <legend>Citations</legend>
        {cites.length === 0 && <p className="an-none">No citations.</p>}
        {cites.map((c, i) => (
          <div key={i} className="sg-cite-edit-row">
            <Input
              size="small"
              aria-label={`Citation ${i + 1} reference`}
              placeholder="anchor:52"
              value={c.ref}
              onChange={(e) => setCites((x) => x.map((y, k) => (k === i ? { ...y, ref: e.target.value } : y)))}
            />
            <Select
              size="small"
              aria-label={`Citation ${i + 1} role`}
              value={c.role}
              onChange={(v: CiteRow["role"]) => setCites((x) => x.map((y, k) => (k === i ? { ...y, role: v } : y)))}
              options={ROLE_OPTIONS}
              style={{ width: 120 }}
            />
            <Button size="small" type="text" onClick={() => setCites((x) => x.filter((_, k) => k !== i))} aria-label={`Remove citation ${i + 1}`}>
              Remove
            </Button>
          </div>
        ))}
        <Button size="small" type="link" className="sg-open" onClick={() => setCites((x) => [...x, { ref: "", role: "supports" }])}>
          Add a citation
        </Button>
      </fieldset>}
      {canAccept && <p className="sg-statement">{ACCEPT_STATEMENT}</p>}
      {(localError || error) && (
        <p className="sg-error" role="alert">
          {localError || error}
        </p>
      )}
      <div className="an-actions">
        {canAccept && (
          <Button
            size="small"
            type="primary"
            loading={save.isPending && save.variables?.accept}
            onClick={() => {
              setLocalError(null);
              save.mutate({ accept: true });
            }}
          >
            Accept with these changes
          </Button>
        )}
        <Button
          size="small"
          type={canAccept ? "default" : "primary"}
          loading={save.isPending && !save.variables?.accept}
          onClick={() => {
            setLocalError(null);
            save.mutate({ accept: false });
          }}
        >
          {canAccept ? "Save without accepting" : "Save changes"}
        </Button>
        <Button size="small" type="text" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

function toText(v: unknown): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "object") return JSON.stringify(v, null, 2);
  return String(v);
}

function label(field: string) {
  const s = field.replace(/_/g, " ");
  return s[0].toUpperCase() + s.slice(1);
}

function statusWord(s: string) {
  return (
    { proposed: "proposed", accepted: "accepted", rejected: "rejected", needs_sources: "needs more sources", unresolved: "unresolved" }[
      s
    ] ?? s
  );
}

function fmt(iso: string) {
  return formatDateTime(iso, { fallback: iso });
}
