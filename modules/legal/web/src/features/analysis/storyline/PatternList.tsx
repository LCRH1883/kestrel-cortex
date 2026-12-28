import { PlusOutlined } from "@caseorg/ui/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, Button, Input, Skeleton } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useNavigate } from "react-router-dom";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { useMenuKit } from "../../claims/menuKit";
import { patternItems } from "./storylineMenus";
import { countsText, storylineApi, writeError, type PatternFields } from "./api";
import type { PatternDetail, PatternSummary } from "./types";

/** The case's pattern hypotheses, at the top of the Patterns tab. Choosing one follows it on the storyline. */
export function PatternList(p: {
  code: string;
  /** The pattern the storyline follows. */
  current?: string;
  patterns: PatternSummary[] | undefined;
  patternsLoading: boolean;
  patternsError?: string;
  patternHref: (localId: string) => string;
  onFocus: (localId: string) => void;
  onCreated: (d: PatternDetail) => void;
}) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const [creating, setCreating] = useState(false);
  return (
      <PanelSection
        title="Patterns"
        count={p.patterns?.length}
        extra={
          <Button size="small" type="text" icon={<PlusOutlined aria-hidden />} onClick={() => setCreating(true)}>
            New pattern
          </Button>
        }
      >
        <p className="an-note an-pad sl-pat-note">A pattern is a hypothesis with review criteria, not a finding.</p>
        {creating && (
          <NewPatternForm
            code={p.code}
            onClose={() => setCreating(false)}
            onCreated={(d) => {
              setCreating(false);
              p.onCreated(d);
            }}
          />
        )}
        {p.patternsLoading ? (
          <div className="u5-pad"><Skeleton active paragraph={{ rows: 2 }} /></div>
        ) : p.patternsError ? (
          <p className="an-pad an-note">{p.patternsError}</p>
        ) : (p.patterns ?? []).length === 0 ? (
          <p className="an-pad an-note">No patterns recorded in this case.</p>
        ) : (
          <div className="sl-patterns">
            {menu}
            {(p.patterns ?? []).map((x) => (
              <div
                key={x.id}
                className="sl-row"
                {...bind(() =>
                  patternItems(kit, p.code, x, {
                    href: p.patternHref(x.local_id),
                    onFocus: () => p.onFocus(x.local_id),
                    go: navigate,
                  }),
                )}
              >
              <ListRow
                withLinks
                selected={p.current === x.local_id}
                title={x.label}
                meta={
                  <RefLink to={p.patternHref(x.local_id)}>
                    <span className="id">{x.local_id}</span>
                  </RefLink>
                }
                secondary={
                  <>
                    <span>Status: {x.status_label}</span>
                    {` · ${countsText(x.counts)}`}
                    {x.span ? ` · ${dateText(x.span.date_label)}` : ""}
                  </>
                }
                onClick={() => p.onFocus(x.local_id)}
              />
              </div>
            ))}
          </div>
        )}
      </PanelSection>
  );
}

const EMPTY: PatternFields = {
  label: "",
  proposition: "",
  criteria: "",
  rationale: "",
};

function NewPatternForm({
  code,
  onClose,
  onCreated,
}: {
  code: string;
  onClose: () => void;
  onCreated: (d: PatternDetail) => void;
}) {
  const [f, setF] = useState<PatternFields>(EMPTY);
  const save = useMutation({
    mutationFn: () =>
      storylineApi.createPattern(code, {
        label: f.label.trim(),
        proposition: f.proposition.trim(),
        criteria: f.criteria.trim(),
        rationale: f.rationale.trim(),
      }),
    onSuccess: onCreated,
  });
  const ok = f.label.trim() && f.proposition.trim();
  return (
    <form
      className="an-form sl-form"
      aria-label="New pattern"
      onSubmit={(e) => {
        e.preventDefault();
        if (ok) save.mutate();
      }}
    >
      <PatternFieldInputs value={f} onChange={setF} />
      <p className="an-note">Recorded as proposed. State it neutrally; members and counterexamples are added next.</p>
      {save.isError && <Alert type="error" showIcon title={writeError(save.error)} />}
      <div className="sl-form-buttons">
        <Button size="small" onClick={onClose}>
          Cancel
        </Button>
        <Button size="small" type="primary" htmlType="submit" loading={save.isPending} disabled={!ok}>
          Create
        </Button>
      </div>
    </form>
  );
}

export function PatternFieldInputs({ value, onChange }: { value: PatternFields; onChange: (v: PatternFields) => void }) {
  const set = (k: keyof PatternFields) => (e: { target: { value: string } }) => onChange({ ...value, [k]: e.target.value });
  return (
    <div className="mp-field sl-fields">
      <label className="cl-meta" htmlFor="sl-f-label">
        Label
      </label>
      <Input id="sl-f-label" size="small" maxLength={300} value={value.label} onChange={set("label")} autoFocus />
      <label className="cl-meta" htmlFor="sl-f-prop">
        Proposition
      </label>
      <Input.TextArea
        id="sl-f-prop"
        autoSize={{ minRows: 2, maxRows: 6 }}
        value={value.proposition}
        onChange={set("proposition")}
      />
      <label className="cl-meta" htmlFor="sl-f-crit">
        Inclusion criteria
      </label>
      <Input.TextArea id="sl-f-crit" autoSize={{ minRows: 2, maxRows: 6 }} value={value.criteria} onChange={set("criteria")} />
      <label className="cl-meta" htmlFor="sl-f-rat">
        Rationale
      </label>
      <Input.TextArea id="sl-f-rat" autoSize={{ minRows: 1, maxRows: 6 }} value={value.rationale} onChange={set("rationale")} />
    </div>
  );
}
