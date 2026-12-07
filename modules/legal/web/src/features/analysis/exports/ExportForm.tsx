import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Checkbox, Input, Radio, Select } from "antd";
import { useEffect, useId, useState } from "react";
import { Problem } from "./Problem";
import { PanelSection } from "@caseorg/ui/shell/parts";
import {
  ALL_FORMATS,
  AUDIENCE_OPTIONS,
  errorText,
  exApi,
  exKeys,
  FORMAT_LABEL,
  formatsFor,
  KIND_OPTIONS,
  pickApi,
  PRIVATE_ONLY_REASON,
  SCOPE_LABEL,
  SCOPES_FOR,
  SVG_UNAVAILABLE_REASON,
  type ScopeKind,
} from "./api";
import type { Audience, ExportFormat, ExportKind, ExportRequest, ExportSummary } from "./types";

export interface FormSeed {
  kind: ExportKind;
  claim?: string;
  incident?: string;
  compare: string[];
}

const PICKER: Record<Exclude<ScopeKind, "case">, "claims" | "incidents" | "arguments" | "views"> = {
  claim: "claims",
  incident: "incidents",
  argument: "arguments",
  view: "views",
};

/** Left panel: what to prepare, for whom, from which part of the case, with which binder edition and formats. */
export function ExportForm({
  code,
  ready,
  seed,
  onKindChange,
  onCreated,
}: {
  code: string;
  ready: boolean;
  seed: FormSeed;
  onKindChange: (k: ExportKind) => void;
  onCreated: (s: ExportSummary) => void;
}) {
  const qc = useQueryClient();
  const ids = {
    title: useId(),
    scope: useId(),
    target: useId(),
    from: useId(),
    to: useId(),
    edition: useId(),
  };
  const kind = seed.kind;
  const [audience, setAudience] = useState<Audience>("private");
  const [title, setTitle] = useState("");
  const [scopeKind, setScopeKind] = useState<ScopeKind>(seed.claim ? "claim" : seed.incident ? "incident" : "case");
  const [scopeId, setScopeId] = useState<string | undefined>(seed.claim ?? seed.incident);
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [editionId, setEditionId] = useState<number | null>(null);
  const [formats, setFormats] = useState<ExportFormat[]>(formatsFor(kind));
  const privateOnly = !!KIND_OPTIONS.find((k) => k.value === kind)?.privateOnly;

  // Keep the choices valid when the kind changes.
  useEffect(() => {
    const allowed = SCOPES_FOR[kind];
    if (!allowed.includes(scopeKind)) {
      setScopeKind(allowed[0]);
      setScopeId(undefined);
    }
    setFormats(formatsFor(kind));
    if (KIND_OPTIONS.find((k) => k.value === kind)?.privateOnly) setAudience("private");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind]);

  const editions = useQuery({
    queryKey: exKeys.editions(code),
    queryFn: () => pickApi.editions(code),
    enabled: ready,
  });
  const pickerKey = scopeKind === "case" ? null : PICKER[scopeKind];
  const targets = useQuery({
    queryKey: exKeys.picker(code, pickerKey ?? "none"),
    queryFn: () => (pickerKey ? pickApi[pickerKey](code) : Promise.resolve([])),
    enabled: ready && !!pickerKey,
  });

  const create = useMutation({
    mutationFn: (body: ExportRequest) => exApi.create(code, body),
    onSuccess: (s) => {
      qc.invalidateQueries({ queryKey: exKeys.list(code) });
      onCreated(s);
    },
  });

  const needsTarget = scopeKind !== "case";
  const datesBad = !!dateFrom && !!dateTo && dateFrom > dateTo;
  const canPrepare =
    ready &&
    (!needsTarget || !!scopeId) &&
    formats.length > 0 &&
    !datesBad &&
    !(privateOnly && audience === "shareable");

  function prepare() {
    const body: ExportRequest = {
      kind,
      audience,
      scope: needsTarget
        ? {
            kind: scopeKind,
            id: scopeKind === "argument" || scopeKind === "view" ? Number(scopeId) : scopeId,
          }
        : { kind: "case" },
      binder_edition_id: editionId,
      formats,
    };
    if (title.trim()) body.title = title.trim();
    if (kind === "relationship" && seed.compare.length) body.compare = seed.compare;
    if (dateFrom) body.date_from = dateFrom;
    if (dateTo) body.date_to = dateTo;
    create.mutate(body);
  }

  const applicable = formatsFor(kind);

  return (
    <form
      className="ex-form"
      aria-label="Prepare a presentation"
      onSubmit={(e) => {
        e.preventDefault();
        if (canPrepare) prepare();
      }}
    >
      <PanelSection title="What">
        <div className="an-pad">
          <Radio.Group
            className="ex-choices"
            aria-label="What to prepare"
            value={kind}
            onChange={(e) => onKindChange(e.target.value as ExportKind)}
          >
            {KIND_OPTIONS.map((k) => {
              const blocked = !!k.privateOnly && audience === "shareable";
              return (
                <Radio key={k.value} value={k.value} disabled={blocked} data-kind={k.value}>
                  <span className="ex-choice-label">{k.label}</span>
                  <span className="ex-choice-hint">{blocked ? PRIVATE_ONLY_REASON : k.hint}</span>
                </Radio>
              );
            })}
          </Radio.Group>
        </div>
      </PanelSection>

      <PanelSection title="Audience">
        <div className="an-pad">
          <Radio.Group
            className="ex-choices"
            aria-label="Audience"
            value={audience}
            onChange={(e) => setAudience(e.target.value as Audience)}
          >
            {AUDIENCE_OPTIONS.map((a) => {
              const blocked = a.value === "shareable" && privateOnly;
              return (
                <Radio key={a.value} value={a.value} disabled={blocked} data-audience={a.value}>
                  <span className="ex-choice-label">{a.label}</span>
                  <span className="ex-choice-hint">{blocked ? PRIVATE_ONLY_REASON : a.hint}</span>
                </Radio>
              );
            })}
          </Radio.Group>
        </div>
      </PanelSection>

      <PanelSection title="From">
        <div className="an-pad ex-fields">
          <label htmlFor={ids.scope}>Part of the case</label>
          <Select
            id={ids.scope}
            size="small"
            value={scopeKind}
            onChange={(v: ScopeKind) => {
              setScopeKind(v);
              setScopeId(v === "claim" ? seed.claim : v === "incident" ? seed.incident : undefined);
            }}
            options={SCOPES_FOR[kind].map((s) => ({
              value: s,
              label: SCOPE_LABEL[s],
            }))}
          />
          {needsTarget && (
            <>
              <label htmlFor={ids.target}>{SCOPE_LABEL[scopeKind]}</label>
              <Select
                id={ids.target}
                size="small"
                showSearch
                optionFilterProp="label"
                placeholder={`Choose ${SCOPE_LABEL[scopeKind].toLowerCase()}`}
                loading={targets.isPending}
                value={scopeId ?? null}
                onChange={(v: string | null) => setScopeId(v ?? undefined)}
                options={targets.data ?? []}
                notFoundContent={targets.isError ? "Could not load the list." : "None in this case."}
              />
            </>
          )}
          {kind === "relationship" && seed.compare.length > 0 && (
            <p className="an-note">Compared cases: {seed.compare.join(", ")}. Only what this case may see is used.</p>
          )}
          <div className="ex-dates">
            <span>
              <label htmlFor={ids.from}>From date</label>
              <Input
                id={ids.from}
                size="small"
                type="date"
                value={dateFrom}
                onChange={(e) => setDateFrom(e.target.value)}
              />
            </span>
            <span>
              <label htmlFor={ids.to}>To date</label>
              <Input id={ids.to} size="small" type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
            </span>
          </div>
          {datesBad && (
            <Problem>The start date is after the end date.</Problem>
          )}
        </div>
      </PanelSection>

      <PanelSection title="Binder references">
        <div className="an-pad ex-fields">
          <label htmlFor={ids.edition}>Frozen binder edition</label>
          <Select
            id={ids.edition}
            size="small"
            loading={editions.isPending}
            value={editionId ?? 0}
            onChange={(v: number) => setEditionId(v || null)}
            options={[
              { value: 0, label: "No paper locations" },
              ...(editions.data ?? []).map((e) => ({
                value: e.id,
                label: e.label,
              })),
            ]}
          />
          <p className="an-note">
            Paper locations (volume, tab, leaf) come only from this edition. A later edition never changes an export
            already prepared. Draft editions are not listed.
          </p>
          {editions.isError && <Problem alert={false}>{errorText(editions.error, "binder")}</Problem>}
        </div>
      </PanelSection>

      <PanelSection title="Details and formats">
        <div className="an-pad ex-fields">
          <label htmlFor={ids.title}>Title (optional)</label>
          <Input
            id={ids.title}
            size="small"
            value={title}
            maxLength={200}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Made from the scope when empty"
          />
          <fieldset className="ex-formats">
            <legend>Formats</legend>
            <Checkbox.Group
              value={formats}
              onChange={(v) =>
                setFormats(
                  Array.from(
                    new Set(["json", ...(v as ExportFormat[]).filter((f) => applicable.includes(f))]),
                  ) as ExportFormat[],
                )
              }
            >
              {ALL_FORMATS.map((f) => {
                const unsupported = !applicable.includes(f);
                return (
                  <Checkbox key={f} value={f} disabled={f === "json" || unsupported}>
                    <span className={unsupported ? "ex-choice-label" : undefined}>{FORMAT_LABEL[f]}</span>
                    {unsupported && <span className="ex-choice-hint">{SVG_UNAVAILABLE_REASON}</span>}
                  </Checkbox>
                );
              })}
            </Checkbox.Group>
          </fieldset>
          <p className="an-note">The data file (JSON) is always kept with the export.</p>
        </div>
      </PanelSection>

      <div className="an-pad ex-submit">
        <Button type="primary" htmlType="submit" disabled={!canPrepare} loading={create.isPending}>
          Prepare
        </Button>
        <p className="an-note">
          Prepared from the private working analysis and frozen when ready. Nothing in it is evidence or a finding.
        </p>
        {create.isError && (
          <Problem>{errorText(create.error, "export")}</Problem>
        )}
      </div>
    </form>
  );
}
