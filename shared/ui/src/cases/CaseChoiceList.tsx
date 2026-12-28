import { Checkbox, Input, Radio } from "antd";
import { useId, useState, type ReactNode } from "react";
import { filterChoices, toggleChoice } from "./caseChoice";
import "./caseChoice.css";

export interface CaseChoice {
  value: string;
  label: ReactNode;
  /** Plain text used by the filter (defaults to the value). */
  text?: string;
  /** A short note after the label, e.g. "already assigned". */
  note?: string;
  disabled?: boolean;
}

/** Above this many cases a filter box appears; the list itself always stays visible. */
const FILTER_FROM = 8;

/**
 * Choose cases from a visible list of checkboxes (or radio buttons for one case) rather than a dropdown.
 * A short list needs no opening and closing, wraps long titles in a narrow panel, and never covers the
 * action button underneath it. A dropdown hides the choices and is hardest to use when several can be chosen.
 */
export function CaseChoiceList({
  label,
  options,
  value,
  onChange,
  multiple = true,
  disabled,
  empty = "No case to choose.",
}: {
  label: string;
  options: CaseChoice[];
  value: string[];
  onChange: (value: string[]) => void;
  multiple?: boolean;
  disabled?: boolean;
  empty?: ReactNode;
}) {
  const id = useId();
  const [query, setQuery] = useState("");
  const filterable = options.length > FILTER_FROM;
  const shown = filterable ? filterChoices(options, query, value) : options;
  const toggle = (code: string, on: boolean) => onChange(toggleChoice(value, code, on, multiple));
  return (
    <fieldset className="case-choice" disabled={disabled} aria-describedby={value.length ? `${id}-count` : undefined}>
      <legend className="case-choice-legend">{label}</legend>
      {filterable && (
        <Input
          size="small"
          allowClear
          placeholder="Filter by code or title"
          aria-label={`Filter ${label.toLowerCase()}`}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      )}
      {options.length === 0 ? (
        <p className="case-choice-empty">{empty}</p>
      ) : (
        <div className="case-choice-items" role={multiple ? "group" : "radiogroup"} aria-label={label}>
          {shown.map((o) => {
            const checked = value.includes(o.value);
            const body = (
              <span className="case-choice-text">
                {o.label}
                {o.note && <span className="case-choice-note"> · {o.note}</span>}
              </span>
            );
            return multiple ? (
              <Checkbox
                key={o.value}
                className="case-choice-item"
                checked={checked}
                disabled={o.disabled}
                onChange={(e) => toggle(o.value, e.target.checked)}
              >
                {body}
              </Checkbox>
            ) : (
              <Radio
                key={o.value}
                className="case-choice-item"
                name={`${id}-case`}
                value={o.value}
                checked={checked}
                disabled={o.disabled}
                onChange={(e) => toggle(o.value, e.target.checked)}
              >
                {body}
              </Radio>
            );
          })}
          {shown.length === 0 && <p className="case-choice-empty">No case matches “{query.trim()}”.</p>}
        </div>
      )}
      {multiple && value.length > 0 && (
        <p id={`${id}-count`} className="case-choice-count" aria-live="polite">
          {value.length} chosen: <span className="mono">{value.join(", ")}</span>
        </p>
      )}
    </fieldset>
  );
}
