import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Select } from "antd";
import { Fragment, useId, type ReactNode } from "react";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { linkedCasesApi, linkedCasesKey } from "@caseorg/api-client/linkedCases";
import { proceedingName } from "@caseorg/ui/cases/proceedingName";

export type Step = 1 | 2 | 3;
const STEPS: { n: Step; label: string }[] = [
  { n: 1, label: "Choose" },
  { n: 2, label: "Arrange" },
  { n: 3, label: "Check and create" },
];

/** The three steps, each one a button; a later step opens only when the choices so far are complete. */
export function ExportSteps({ step, canGo, onGo }: { step: Step; canGo: boolean; onGo: (s: Step) => void }) {
  return (
    <nav className="ex-steps" aria-label="Steps">
      {STEPS.map((s) => (
        <Fragment key={s.n}>
          {s.n > 1 && <span className="ex-step-line" aria-hidden />}
          <button type="button" className="ex-step" aria-current={s.n === step ? "step" : undefined}
            disabled={s.n > step && !canGo} onClick={() => onGo(s.n)}>
            <span className="ex-step-n num">{s.n}</span>
            {s.label}
          </button>
        </Fragment>
      ))}
    </nav>
  );
}

/** `below`: the list under it already shows what is left out. */
export function CourtEditionNote({ below }: { below?: boolean }) {
  return (
    <Alert
      type="warning"
      showIcon
      className="ex-court-note"
      title={<>
        <strong>The court edition leaves things out, and the files do not say so.</strong> It drops your notes,
        explanations, gaps, review prompts and task text, and anything that rests on a source not cleared for sharing.{" "}
        {below ? "The list below shows what is left out." : "The last step shows what is left out, before you create it."}
      </>}
    />
  );
}

/** Relationship diagrams can show other cases' tags; only what this case may see is used. */
export function CompareField({ code, value, onChange }: { code: string; value: string[]; onChange: (codes: string[]) => void }) {
  const id = useId();
  const cases = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const links = useQuery({ queryKey: linkedCasesKey(code), queryFn: () => linkedCasesApi.list(code) });
  const linked = new Set((links.data ?? []).map((l) => l.case.code));
  return (
    <div className="ex-field ex-field--wide">
      <label htmlFor={id}>Compare with</label>
      <Select
        id={id}
        mode="multiple"
        placeholder="Only this case"
        value={value}
        loading={cases.isPending}
        notFoundContent="No other cases"
        onChange={onChange}
        options={(cases.data ?? [])
          .filter((p) => p.code !== code)
          .sort((a, b) => Number(linked.has(b.code)) - Number(linked.has(a.code)))
          .map((p) => ({ value: p.code, label: `${p.code} · ${proceedingName(p)}${linked.has(p.code) ? " (linked)" : ""}` }))}
      />
      <span className="ex-hint">Only what this case may see is used.</span>
    </div>
  );
}

export interface CheckRow {
  step: Step;
  title: string;
  text: string;
}

/** Step 3: what the copy will hold and leave out, then the choices in words, each with a way back to change it. */
export function ExportCheck({ heading, shareable, rows, onChange, children }: {
  heading: string;
  shareable: boolean;
  rows: CheckRow[];
  onChange: (s: Step) => void;
  /** The facts about this copy, above the choices. */
  children: ReactNode;
}) {
  return (
    <section className="ex-part">
      <h2>{heading}</h2>
      {shareable && <CourtEditionNote below />}
      {children}
      <h3>Your choices</h3>
      <ul className="ex-check" aria-label="Your choices">
        {rows.map((r) => (
          <li key={r.title}>
            <div>
              <div>{r.title}</div>
              <div className="ex-hint">{r.text}</div>
            </div>
            <Button type="link" size="small" aria-label={`Change ${r.title}`} onClick={() => onChange(r.step)}>Change</Button>
          </li>
        ))}
      </ul>
      <p className="ex-hint">
        Made from the private working analysis. Nothing in it is evidence or a finding, and later changes to the case do not
        change it.
      </p>
    </section>
  );
}
