import { CheckOutlined, CloseOutlined, EditOutlined, LockOutlined, UndoOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Input, Radio } from "antd";
import { useEffect, useId, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { factChronologyKey } from "../timeline/factRows";
import { errorText, sgApi, sgKeys } from "./api";
import { SuggestionEditForm } from "./SuggestionEditForm";
import type { ReviewAction, SuggestionDetail } from "./types";
import "@caseorg/core-web/features/ai/aiMark.css";

type NoteAction = "reject" | "needs_sources" | "unresolved";
/** Decisions that add nothing. Setting it aside needs a note; a reason for rejecting is optional. */
const NOTE_ACTIONS: { value: NoteAction; button: string; hint: string }[] = [
  {
    value: "reject",
    button: "Reject",
    hint: "Nothing is added. If you give a reason, AI is told it the next time it suggests things here.",
  },
  {
    value: "needs_sources",
    button: "Request more sources",
    hint: "Sets it aside until more sources are found. Nothing is added.",
  },
  { value: "unresolved", button: "Leave unresolved", hint: "Keeps it without a decision. Nothing is added." },
];

export function SuggestionReview({ code, s }: { code: string; s: SuggestionDetail }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [mode, setMode] = useState<"decide" | "edit">("decide");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [day, setDay] = useState<number | null>(null); // index in date_choices, or -1 for "leave the date open"
  const ids = { err: useId(), blocked: useId(), day: useId() };
  const dateChoices = s.date_choices ?? [];

  useEffect(() => setError(null), [mode]);

  function refresh(next?: SuggestionDetail) {
    if (next) qc.setQueryData(sgKeys.detail(code, s.local_id), next);
    qc.invalidateQueries({ queryKey: sgKeys.all(code) });
    if (s.fact || s.provenance.rule === "source-reported-date-v1") {
      void qc.invalidateQueries({ queryKey: factChronologyKey(code) });
    }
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
        for (const key of ["graph", "brief", "matrix", "chronology", "timeline", "analysis-timeline"]) {
          void qc.invalidateQueries({ queryKey: [key, code] });
        }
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

  // Decided: nothing to do here but reopen a rejected one.
  if (s.accepted) return null;
  const why = note.trim();
  const errorLine = error && <p className="sg-error" id={ids.err} role="alert">{error}</p>;
  const busy = (action: ReviewAction) => review.isPending && review.variables?.action === action;
  const reopen = (
    <Button icon={<UndoOutlined aria-hidden />} title="Returns it to “proposed”, waiting for review" loading={busy("reopen")}
      onClick={() => review.mutate({ action: "reopen" })}>
      Reopen
    </Button>
  );
  if (s.status === "rejected")
    return <div className="ai-decide sg-review">{errorLine}<div className="ai-decide-buttons">{reopen}</div></div>;

  const proposed = s.status === "proposed";
  const blocked = !s.citations_ok || s.problems.length > 0;
  if (mode === "edit")
    return <SuggestionEditForm code={code} s={s} canAccept={proposed} onDone={() => setMode("decide")} onFail={onFail} error={error} />;

  function decide(action: NoteAction) {
    if (action !== "reject" && !why) {
      setError("Add a note: say why, so the decision can be understood later.");
      return;
    }
    setError(null);
    review.mutate({ action, note: why });
  }
  function accept() {
    if (dateChoices.length > 0 && day === null) {
      setError("Choose which date is right, or leave the date open.");
      return;
    }
    setError(null);
    const chosen = day === null ? undefined : dateChoices[day];
    review.mutate({ action: "accept", ...(chosen ? { edits: { date: chosen.date } } : {}) });
  }

  return (
    <div className="ai-decide sg-review">
      {proposed && dateChoices.length > 0 && (
        <div className="sg-field">
          <span id={ids.day}>Which date is right?</span>
          <Radio.Group
            aria-labelledby={ids.day}
            value={day}
            onChange={(e) => {
              setDay(e.target.value as number);
              setError(null);
            }}
            options={[...dateChoices.map((c, i) => ({ value: i, label: c.label })), { value: -1, label: "Leave the date open" }]}
          />
        </div>
      )}
      {proposed && blocked && <p className="sg-blocked" id={ids.blocked}><LockOutlined aria-hidden /> Accept is off until the problems above are fixed.</p>}
      <Input.TextArea aria-label="Note or reason" autoSize={{ minRows: 1, maxRows: 5 }} value={note} maxLength={2000}
        placeholder="Reason for rejecting (optional)" onChange={(e) => setNote(e.target.value)} />
      {errorLine}
      <div className="ai-decide-buttons">
        {proposed ? (
          <Button type="primary" icon={<CheckOutlined aria-hidden />} disabled={blocked} loading={busy("accept")}
            aria-describedby={blocked ? ids.blocked : undefined} onClick={accept}>
            Accept
          </Button>
        ) : reopen}
        <Button icon={<EditOutlined aria-hidden />} onClick={() => setMode("edit")}>Edit</Button>
        <Button icon={<CloseOutlined aria-hidden />} title={NOTE_ACTIONS[0].hint} loading={busy("reject")} onClick={() => decide("reject")}>Reject</Button>
        <MoreMenu label="Other decisions" items={NOTE_ACTIONS.filter((a) => a.value !== "reject" && a.value !== s.status).map((a) => ({
          key: a.value,
          label: <span title={a.hint}>{a.button} (needs a note)</span>,
          onSelect: () => decide(a.value),
        }))} />
      </div>
    </div>
  );
}
