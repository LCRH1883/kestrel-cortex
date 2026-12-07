import { PlusOutlined } from "@ant-design/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, Button, Input, Segmented, Select, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useNavigate } from "react-router-dom";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { useMenuKit } from "../../claims/menuKit";
import { patternItems } from "./storylineMenus";
import { TextAction } from "../../claims/ui";
import { countsText, FOCUS_KINDS, storylineApi, writeError, type PatternFields, type StorylineRequest } from "./api";
import type { PatternDetail, PatternSummary, StorylineFocus } from "./types";

interface Props {
  code: string;
  req: StorylineRequest;
  onFocus: (kind: StorylineFocus, id?: string) => void;
  onChange: (c: Partial<Pick<StorylineRequest, "compare" | "mode" | "from" | "to">>) => void;
  parties: { value: string; label: string }[];
  incidents: { value: string; label: string }[];
  patterns: PatternSummary[] | undefined;
  patternsLoading: boolean;
  patternsError?: string;
  patternHref: (localId: string) => string;
  onCreated: (p: PatternDetail) => void;
}

/** Left panel: focus (person, incident or pattern), date window, and the case's pattern hypotheses (compared cases are in the analysis tab bar). */
export function FocusPanel(p: Props) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const [kind, setKind] = useState<StorylineFocus>(p.req.focusKind ?? "party");
  useEffect(() => {
    if (p.req.focusKind) setKind(p.req.focusKind);
  }, [p.req.focusKind]);
  const shownKind = kind;
  const options =
    shownKind === "party"
      ? p.parties
      : shownKind === "incident"
        ? p.incidents
        : (p.patterns ?? []).map((x) => ({
            value: x.local_id,
            label: `${x.local_id} · ${x.label}`,
          }));
  const [creating, setCreating] = useState(false);

  return (
    <div className="mp-filters tl-lens sl-left">
      <PanelSection title="Focus">
        <div className="an-pad mp-field">
          <span className="cl-meta" id="sl-kind-label">
            Follow
          </span>
          <Segmented
            size="small"
            aria-labelledby="sl-kind-label"
            value={shownKind}
            onChange={(v) => setKind(v as StorylineFocus)}
            options={FOCUS_KINDS.map((k) => ({
              value: k.value,
              label: k.value === "party" ? "Person" : k.label,
            }))}
          />
          <label className="cl-meta" htmlFor="sl-focus">
            {FOCUS_KINDS.find((k) => k.value === shownKind)?.label}
          </label>
          <Select
            id="sl-focus"
            size="small"
            showSearch
            optionFilterProp="label"
            placeholder={`Choose ${shownKind === "party" ? "a person or organisation" : shownKind === "incident" ? "an incident" : "a pattern"}`}
            style={{ width: "100%" }}
            value={p.req.focusKind === shownKind ? (p.req.focusId ?? null) : null}
            options={options}
            notFoundContent={shownKind === "pattern" ? "No patterns in this case yet" : "Nothing recorded in this case"}
            onChange={(v: string) => p.onFocus(shownKind, v)}
          />
          <p className="an-note">
            Lanes show the items recorded for the focus over time. A line between items is a recorded relation, not a finding that
            one caused the other.
          </p>
        </div>
      </PanelSection>

      <PanelSection title="Dates">
        <div className="an-pad mp-field">
          <span className="cl-meta" id="sl-window-label">
            Window
          </span>
          <div className="tl-window" role="group" aria-labelledby="sl-window-label">
            <Input
              size="small"
              type="date"
              aria-label="Window from"
              value={p.req.from ?? ""}
              max={p.req.to}
              onChange={(e) => p.onChange({ from: e.target.value || undefined })}
            />
            <Input
              size="small"
              type="date"
              aria-label="Window to"
              value={p.req.to ?? ""}
              min={p.req.from}
              onChange={(e) => p.onChange({ to: e.target.value || undefined })}
            />
          </div>
          {(p.req.from || p.req.to) && (
            <TextAction onClick={() => p.onChange({ from: undefined, to: undefined })}>Show all dates</TextAction>
          )}
        </div>
      </PanelSection>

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
          <Skeleton active paragraph={{ rows: 2 }} style={{ padding: 12 }} />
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
                style={{ display: "contents" }}
                {...bind(() =>
                  patternItems(kit, p.code, x, {
                    href: p.patternHref(x.local_id),
                    onFocus: () => p.onFocus("pattern", x.local_id),
                    go: navigate,
                  }),
                )}
              >
              <ListRow
                withLinks
                selected={p.req.focusKind === "pattern" && p.req.focusId === x.local_id}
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
                    {x.span ? ` · ${x.span.date_label}` : ""}
                  </>
                }
                onClick={() => p.onFocus("pattern", x.local_id)}
              />
              </div>
            ))}
          </div>
        )}
      </PanelSection>
    </div>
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
