import { useQuery } from "@tanstack/react-query";
import { Select } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { pickerApi, sgKeys, type PickOption } from "./api";
import type { InferenceGroup, InferenceRef, SuggestionDetail, SuggestionReference } from "./types";

/** The conclusion and premise groups of a reasoning-step suggestion, as edited before saving. */
export interface InferenceRefs {
  conclusion: InferenceRef;
  groups: InferenceGroup[];
}

type Choice = "prop" | "element" | "claim" | "use" | "inference" | "suggestion";

const CHOICE_LABEL: Record<Choice, string> = {
  prop: "Proposition",
  element: "Legal element",
  claim: "Allegation",
  use: "Evidence use",
  inference: "Reasoning step",
  suggestion: "Open suggestion",
};
const CONCLUSION_CHOICES: Choice[] = ["prop", "element", "claim", "suggestion"];
const PREMISE_CHOICES: Choice[] = ["prop", "inference", "use", "suggestion"];
const PLACEHOLDER = /^SG\d+$/;

export function initialRefs(s: SuggestionDetail): InferenceRefs {
  const p = s.payload as { conclusion?: InferenceRef; groups?: InferenceGroup[] };
  return {
    conclusion: { ...(p.conclusion ?? { kind: "prop", id: "" }) },
    groups: (p.groups ?? []).map((g) => ({ ...g, premises: g.premises.map((q) => ({ ...q })) })),
  };
}

export function refsChanged(a: InferenceRefs, b: InferenceRefs) {
  return JSON.stringify(a) !== JSON.stringify(b);
}

const refText = (r: InferenceRef) => `${r.kind}:${r.id}`;

/**
 * References of a reasoning-step suggestion, one row each: the record it names now (a link), or the problem, and a
 * picker to point it at another record of the right kind in this proceeding, or at an open suggestion that would
 * create one (a placeholder such as prop:SG3, replaced automatically when that suggestion is accepted).
 */
export function InferenceRefsEditor({
  code,
  s,
  value,
  onChange,
}: {
  code: string;
  s: SuggestionDetail;
  value: InferenceRefs;
  onChange: (next: InferenceRefs) => void;
}) {
  const initial = initialRefs(s);
  const resolved = s.references ?? [];
  const find = (slot: SuggestionReference["slot"], group: number | null, index: number | null) =>
    resolved.find((r) => r.slot === slot && r.group === group && r.index === index);

  return (
    <fieldset className="sg-cite-edit sg-refs-edit">
      <legend>References</legend>
      <p className="an-note">
        Point a reference at another record of this proceeding, or at an open suggestion that would create one. A suggestion
        reference is replaced by the new record when that suggestion is accepted.
      </p>
      <ol className="sg-refs">
        <RefRow
          code={code}
          self={s.local_id}
          label="Conclusion"
          choices={CONCLUSION_CHOICES}
          current={value.conclusion}
          original={initial.conclusion}
          resolved={find("conclusion", null, null)}
          onPick={(r) => onChange({ ...value, conclusion: r })}
        />
        {value.groups.map((g, gi) =>
          g.premises.map((q, qi) => (
            <RefRow
              key={`${gi}-${qi}`}
              code={code}
              self={s.local_id}
              label={`Group ${g.label} premise ${qi + 1}`}
              choices={PREMISE_CHOICES}
              current={q}
              original={initial.groups[gi]?.premises[qi]}
              resolved={find("premise", gi, qi)}
              onPick={(r) =>
                onChange({
                  ...value,
                  groups: value.groups.map((x, xi) =>
                    xi !== gi ? x : { ...x, premises: x.premises.map((y, yi) => (yi === qi ? { ...r, ...(y.note ? { note: y.note } : {}) } : y)) },
                  ),
                })
              }
            />
          )),
        )}
      </ol>
    </fieldset>
  );
}

function choiceOf(r: InferenceRef): Choice {
  if (PLACEHOLDER.test(r.id)) return "suggestion";
  return (["prop", "element", "claim", "use", "inference"] as Choice[]).includes(r.kind as Choice) ? (r.kind as Choice) : "prop";
}

function RefRow({
  code,
  self,
  label,
  choices,
  current,
  original,
  resolved,
  onPick,
}: {
  code: string;
  self: string;
  label: string;
  choices: Choice[];
  current: InferenceRef;
  original: InferenceRef | undefined;
  resolved: SuggestionReference | undefined;
  onPick: (r: InferenceRef) => void;
}) {
  const [choice, setChoice] = useState<Choice>(() => (choices.includes(choiceOf(current)) ? choiceOf(current) : choices[0]));
  const [claim, setClaim] = useState<string | undefined>(undefined);
  const changed = !original || refText(original) !== refText(current);
  const premise = choices.includes("inference");
  const [pickedLabel, setPickedLabel] = useState<string>("");

  const claims = useQuery({
    queryKey: sgKeys.pickers(code, "claims"),
    queryFn: () => pickerApi.claims(code),
    enabled: choice === "claim" || choice === "element",
  });
  const options = useQuery({
    queryKey: sgKeys.pickers(code, choice === "element" ? `element:${claim ?? ""}` : choice === "suggestion" ? `sg:${premise}` : choice),
    queryFn: async (): Promise<PickOption[]> => {
      switch (choice) {
        case "prop":
          return pickerApi.propositions(code);
        case "inference":
          return pickerApi.inferences(code);
        case "use":
          return pickerApi.uses(code);
        case "claim":
          return pickerApi.claims(code);
        case "element":
          return pickerApi.elements(code, claim!);
        case "suggestion": {
          const props = await pickerApi.openSuggestions(code, "proposition");
          const steps = premise ? await pickerApi.openSuggestions(code, "inference") : [];
          return [
            ...props.map((o) => ({ value: `prop:${o.value}`, label: o.label })),
            ...steps.map((o) => ({ value: `inference:${o.value}`, label: o.label })),
          ].filter((o) => o.value.split(":")[1] !== self);
        }
      }
    },
    enabled: choice !== "element" || !!claim,
  });

  // The record select's value: the current reference in the form the options use.
  const selected =
    choice === "suggestion" ? (PLACEHOLDER.test(current.id) ? refText(current) : undefined) : current.kind === choice ? current.id : undefined;

  function pick(v: string, label: string) {
    setPickedLabel(label);
    if (choice === "suggestion") {
      const [kind, id] = v.split(":");
      onPick({ kind, id });
    } else {
      onPick({ kind: choice, id: v });
    }
  }

  const ids = `${label.replace(/\s+/g, "-").toLowerCase()}`;
  return (
    <li className={`sg-ref-row${!changed && resolved?.problem ? " sg-cite-bad" : ""}`}>
      <div className="sg-cite-head">
        <span className="sg-role">{label}</span>
        <code className="sg-ref">{refText(current)}</code>
      </div>
      {changed ? (
        <p className="sg-ref-now">
          {pickedLabel || refText(current)}
          <span className="cl-meta">
            {" "}
            · changed from <code className="sg-ref">{original ? refText(original) : "nothing"}</code>; checked again when you save
          </span>
        </p>
      ) : resolved ? (
        <>
          <p className="sg-ref-now">{resolved.href ? <RefLink to={resolved.href}>{resolved.label}</RefLink> : resolved.label}</p>
          {resolved.problem && (
            <p className="sg-ref-problem">
              <span className="warn-line">
                <span className="dot m-warn" aria-hidden />
                <span>{resolved.problem}</span>
              </span>
            </p>
          )}
        </>
      ) : null}
      <div className="sg-cite-edit-row sg-ref-pick">
        <Select
          size="small"
          aria-label={`${label}: kind of record`}
          value={choice}
          onChange={(v: Choice) => {
            setChoice(v);
            setClaim(undefined);
          }}
          options={choices.map((c) => ({ value: c, label: CHOICE_LABEL[c] }))}
          style={{ width: 140 }}
        />
        {choice === "element" && (
          <Select
            size="small"
            showSearch
            optionFilterProp="label"
            aria-label={`${label}: allegation`}
            placeholder="Allegation"
            value={claim}
            loading={claims.isFetching}
            onChange={(v: string) => setClaim(v)}
            options={claims.data ?? []}
            style={{ width: 120 }}
            popupMatchSelectWidth={320}
          />
        )}
        <Select
          size="small"
          showSearch
            optionFilterProp="label"
          aria-label={`${label}: record`}
          aria-describedby={`${ids}-hint`}
          className="sg-ref-select"
          placeholder={choice === "element" && !claim ? "Choose an allegation first" : `Choose ${CHOICE_LABEL[choice].toLowerCase()}`}
          disabled={choice === "element" && !claim}
          loading={options.isFetching}
          value={selected}
          onChange={(v: string, o) => pick(v, (o as PickOption | undefined)?.label ?? v)}
          options={options.data ?? []}
          notFoundContent={options.isError ? "Could not load the list." : "Nothing to choose."}
          popupMatchSelectWidth={360}
        />
      </div>
      <span id={`${ids}-hint`} className="sg-sr">
        Replaces the {label.toLowerCase()} reference. The server checks it again when you save.
      </span>
    </li>
  );
}
