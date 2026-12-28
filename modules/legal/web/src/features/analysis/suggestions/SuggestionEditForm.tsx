import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Input, Select } from "antd";
import { useId, useState } from "react";
import { factChronologyKey } from "../timeline/factRows";
import { FIELD_CHOICES, sgApi, sgKeys } from "./api";
import { InferenceRefsEditor, initialRefs, refsChanged, type InferenceRefs } from "./InferenceRefsEditor";
import { label, ROLE_LABEL, toText } from "./suggestionText";
import type { SuggestionCitation, SuggestionDetail } from "./types";

type CiteRow = { ref: string; role: SuggestionCitation["role"] };
const ROLE_OPTIONS = (Object.keys(ROLE_LABEL) as SuggestionCitation["role"][]).map((r) => ({ value: r, label: ROLE_LABEL[r] }));

/**
 * Rationale, the editable payload fields as simple inputs (objects as JSON) and the citations (opaque references such
 * as anchor:52, which the server re-checks). Save, or — while proposed — accept with the changes.
 */
export function SuggestionEditForm({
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
      if (s.fact || s.provenance.rule === "source-reported-date-v1") {
        void qc.invalidateQueries({ queryKey: factChronologyKey(code) });
      }
      if (accepted) {
        for (const key of ["graph", "brief", "matrix", "chronology", "timeline", "analysis-timeline"]) {
          void qc.invalidateQueries({ queryKey: [key, code] });
        }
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
    <div className="ai-decide sg-review" role="form" aria-label={`Edit ${s.local_id}`}>
      <p className="sg-quiet">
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
              <Input aria-labelledby={id} value={values[f]} onChange={(e) => setValues((v) => ({ ...v, [f]: e.target.value }))} />
            )}
          </label>
        );
      })}
      {isStep && <InferenceRefsEditor code={code} s={s} value={refs} onChange={setRefs} />}
      {s.provenance.rule !== "fact-spans-v1" && <fieldset className="sg-cite-edit">
        <legend>Citations</legend>
        {cites.length === 0 && <p className="sg-quiet">No citations.</p>}
        {cites.map((c, i) => (
          <div key={i} className="sg-cite-edit-row">
            <Input
              aria-label={`Citation ${i + 1} reference`}
              placeholder="anchor:52"
              value={c.ref}
              onChange={(e) => setCites((x) => x.map((y, k) => (k === i ? { ...y, ref: e.target.value } : y)))}
            />
            <Select
              aria-label={`Citation ${i + 1} role`}
              value={c.role}
              onChange={(v: CiteRow["role"]) => setCites((x) => x.map((y, k) => (k === i ? { ...y, role: v } : y)))}
              options={ROLE_OPTIONS}
              className="sg-cite-role"
            />
            <Button type="text" onClick={() => setCites((x) => x.filter((_, k) => k !== i))} aria-label={`Remove citation ${i + 1}`}>
              Remove
            </Button>
          </div>
        ))}
        <Button type="link" className="sg-open" onClick={() => setCites((x) => [...x, { ref: "", role: "supports" }])}>
          Add a citation
        </Button>
      </fieldset>}
      {(localError || error) && (
        <p className="sg-error" role="alert">
          {localError || error}
        </p>
      )}
      <div className="ai-decide-buttons">
        {canAccept && (
          <Button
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
          type={canAccept ? "default" : "primary"}
          loading={save.isPending && !save.variables?.accept}
          onClick={() => {
            setLocalError(null);
            save.mutate({ accept: false });
          }}
        >
          {canAccept ? "Save without accepting" : "Save changes"}
        </Button>
        <Button type="text" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </div>
  );
}
