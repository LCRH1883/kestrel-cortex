import { ArrowLeftOutlined, ArrowRightOutlined, LockOutlined } from "@caseorg/ui/icons";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Checkbox, Input, Radio, Select } from "antd";
import { useEffect, useId, useState } from "react";
import { ExportFacts } from "./ExportFacts";
import { CompareField, CourtEditionNote, ExportCheck, ExportSteps, type Step } from "./exportFormParts";
import { Problem } from "./Problem";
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

/** Three steps: what to make and for whom, how to arrange it, then a check of the choices before it is made. */
export function ExportForm({
  code,
  ready,
  seed,
  onKindChange,
  onCompareChange,
  onCreated,
}: {
  code: string;
  ready: boolean;
  seed: FormSeed;
  onKindChange: (k: ExportKind) => void;
  onCompareChange: (codes: string[]) => void;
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
  const [step, setStep] = useState<Step>(1);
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
      setStep(1);
    },
  });

  const needsTarget = scopeKind !== "case";
  const datesBad = !!dateFrom && !!dateTo && dateFrom > dateTo;
  const chosen = ready && (!needsTarget || !!scopeId) && !datesBad && !(privateOnly && audience === "shareable");
  const canPrepare = chosen && formats.length > 0;

  function request(): ExportRequest {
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
    return body;
  }

  const kindLabel = KIND_OPTIONS.find((k) => k.value === kind)?.label ?? kind;
  const edition = editions.data?.find((e) => e.id === editionId);
  const targetLabel = targets.data?.find((t) => t.value === scopeId)?.label ?? scopeId;
  const part = needsTarget ? `${SCOPE_LABEL[scopeKind]}: ${targetLabel ?? "not chosen"}` : SCOPE_LABEL.case;
  const dates = dateFrom && dateTo
    ? `${formatDate(dateFrom)} to ${formatDate(dateTo)}`
    : dateFrom ? `From ${formatDate(dateFrom)}` : dateTo ? `Up to ${formatDate(dateTo)}` : "All dates";
  const compared = kind === "relationship" ? seed.compare : [];

  return (
    <form
      className="ex-form"
      aria-label="Prepare a presentation"
      onSubmit={(e) => {
        e.preventDefault();
        if (step < 3) {
          if (chosen) setStep((step + 1) as Step);
        } else if (canPrepare && !create.isPending) create.mutate(request());
      }}
    >
      <ExportSteps step={step} canGo={chosen} onGo={setStep} />
      <div className="ex-scroll">
        {step === 1 && (
          <>
            <section className="ex-part">
              <h2>What do you want to make?</h2>
              <Radio.Group className="ex-choices" aria-label="What to prepare" value={kind}
                onChange={(e) => onKindChange(e.target.value as ExportKind)}>
                {KIND_OPTIONS.map((k) => {
                  const blocked = !!k.privateOnly && audience === "shareable";
                  return (
                    <Radio key={k.value} value={k.value} disabled={blocked} data-kind={k.value}>
                      <span className="ex-choice-label">
                        {k.label}
                        {k.privateOnly && <span className="ex-private"><LockOutlined aria-hidden /> Private only</span>}
                      </span>
                      <span className="ex-choice-hint">{blocked ? PRIVATE_ONLY_REASON : k.hint}</span>
                    </Radio>
                  );
                })}
              </Radio.Group>
            </section>

            <section className="ex-part">
              <h2>Who is it for?</h2>
              <Radio.Group className="ex-choices" aria-label="Audience" value={audience}
                onChange={(e) => setAudience(e.target.value as Audience)}>
                {AUDIENCE_OPTIONS.map((a) => {
                  const blocked = a.value === "shareable" && privateOnly;
                  return (
                    <Radio key={a.value} value={a.value} disabled={blocked} data-audience={a.value}>
                      <span className="ex-choice-label">{a.label}</span>
                      <span className="ex-choice-hint">{blocked ? `${kindLabel} is private only. ${PRIVATE_ONLY_REASON}` : a.hint}</span>
                    </Radio>
                  );
                })}
              </Radio.Group>
              {audience === "shareable" && <CourtEditionNote />}
            </section>

            <section className="ex-part">
              <h2>Which part of the case?</h2>
              <div className="ex-fields">
                <div className="ex-field">
                  <label htmlFor={ids.scope}>Part of the case</label>
                  <Select
                    id={ids.scope}
                    value={scopeKind}
                    onChange={(v: ScopeKind) => {
                      setScopeKind(v);
                      setScopeId(v === "claim" ? seed.claim : v === "incident" ? seed.incident : undefined);
                    }}
                    options={SCOPES_FOR[kind].map((s) => ({ value: s, label: SCOPE_LABEL[s] }))}
                  />
                </div>
                {needsTarget && (
                  <div className="ex-field">
                    <label htmlFor={ids.target}>{SCOPE_LABEL[scopeKind]}</label>
                    <Select
                      id={ids.target}
                      showSearch
                      optionFilterProp="label"
                      placeholder={`Choose ${SCOPE_LABEL[scopeKind].toLowerCase()}`}
                      loading={targets.isPending}
                      value={scopeId ?? null}
                      onChange={(v: string | null) => setScopeId(v ?? undefined)}
                      options={targets.data ?? []}
                      notFoundContent={targets.isError ? "Could not load the list." : "None in this case."}
                    />
                  </div>
                )}
                <div className="ex-field ex-field--date">
                  <label htmlFor={ids.from}>From date (optional)</label>
                  <Input id={ids.from} type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
                </div>
                <div className="ex-field ex-field--date">
                  <label htmlFor={ids.to}>To date (optional)</label>
                  <Input id={ids.to} type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
                </div>
                {kind === "relationship" && <CompareField code={code} value={seed.compare} onChange={onCompareChange} />}
              </div>
              {datesBad && <Problem>The start date is after the end date.</Problem>}
            </section>
          </>
        )}

        {step === 2 && (
          <>
            <section className="ex-part">
              <h2>Title and paper places</h2>
              <div className="ex-fields">
                <div className="ex-field ex-field--wide">
                  <label htmlFor={ids.title}>Title (optional)</label>
                  <Input id={ids.title} value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)}
                    placeholder="Made from the part of the case when empty" />
                </div>
                <div className="ex-field ex-field--wide">
                  <label htmlFor={ids.edition}>Frozen binder edition</label>
                  <Select
                    id={ids.edition}
                    showSearch
                    optionFilterProp="label"
                    loading={editions.isPending}
                    value={editionId ?? 0}
                    onChange={(v: number) => setEditionId(v || null)}
                    options={[
                      { value: 0, label: "No paper locations" },
                      ...(editions.data ?? []).map((e) => ({ value: e.id, label: e.label })),
                    ]}
                  />
                </div>
              </div>
              <p className="ex-hint">Volume, tab and leaf come only from this edition. Draft editions are not listed.</p>
              {editions.isError && <Problem alert={false}>{errorText(editions.error, "binder")}</Problem>}
            </section>
            <section className="ex-part">
              <h2>Which files?</h2>
              <Checkbox.Group
                className="ex-formats"
                aria-label="Formats"
                value={formats}
                onChange={(v) => {
                  const picked = (v as ExportFormat[]).filter((f) => formatsFor(kind).includes(f));
                  setFormats([...new Set<ExportFormat>(["json", ...picked])]);
                }}
              >
                {ALL_FORMATS.map((f) => {
                  const unsupported = !formatsFor(kind).includes(f);
                  return (
                    <Checkbox key={f} value={f} disabled={f === "json" || unsupported}>
                      <span className="ex-choice-label">{FORMAT_LABEL[f]}</span>
                      {unsupported && <span className="ex-choice-hint">{SVG_UNAVAILABLE_REASON}</span>}
                      {f === "json" && <span className="ex-choice-hint">Always kept with the export.</span>}
                    </Checkbox>
                  );
                })}
              </Checkbox.Group>
            </section>
          </>
        )}

        {step === 3 && (
          <ExportCheck
            heading={title.trim() || kindLabel}
            shareable={audience === "shareable"}
            onChange={setStep}
            rows={[
              { step: 1, title: kindLabel, text: AUDIENCE_OPTIONS.find((a) => a.value === audience)?.label ?? "" },
              { step: 1, title: part, text: compared.length ? `${dates}. Compared with ${compared.join(", ")}.` : dates },
              edition
                ? { step: 2, title: edition.label, text: "This edition is frozen, so the paper places in the file will not go out of date." }
                : { step: 2, title: "No paper locations", text: "Sources are cited without a volume, tab or leaf." },
              { step: 2, title: `Files: ${formats.map((f) => FORMAT_LABEL[f]).join(", ")}`, text: "The data file is always kept with the export." },
            ]}
          >
            {canPrepare && <ExportFacts code={code} body={request()} />}
          </ExportCheck>
        )}
      </div>
      {create.isError && <div className="ex-pad"><Problem>{errorText(create.error, "export")}</Problem></div>}
      <div className="ex-foot">
        {step > 1 && <Button icon={<ArrowLeftOutlined />} onClick={() => setStep((step - 1) as Step)}>Back</Button>}
        <span className="ex-foot-text">
          {step === 3 ? "The copy is frozen once it is made." : `${kindLabel} · ${audience === "shareable" ? "court edition" : "private"} · ${part}`}
        </span>
        {/* The second click of a double-click must not press the next step's button. */}
        {step < 3 ? (
          <Button key={step} type="primary" htmlType="submit" disabled={!chosen} onClick={(e) => e.detail > 1 && e.preventDefault()}>
            {step === 1 ? "Next: Arrange" : "Next: Check"} <ArrowRightOutlined />
          </Button>
        ) : (
          <Button key="create" type="primary" htmlType="submit" disabled={!canPrepare} loading={create.isPending}
            onClick={(e) => e.detail > 1 && e.preventDefault()}>
            Create
          </Button>
        )}
      </div>
    </form>
  );
}
