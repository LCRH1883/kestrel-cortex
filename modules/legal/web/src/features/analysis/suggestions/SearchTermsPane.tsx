import { DeleteOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Input, Popconfirm, Segmented, Select, Skeleton } from "antd";
import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { errorText, pickerApi, sgApi, sgKeys, TERM_KINDS, type TermKind } from "./api";

type TargetKind = "event" | "incident" | "prop";
const TARGET_KINDS: { value: TargetKind; label: string }[] = [
  { value: "event", label: "Event" },
  { value: "incident", label: "Incident" },
  { value: "prop", label: "Proposition" },
];

/**
 * Right panel "Search terms": extra words (aliases, synonyms, tags) that make ordinary search find a record. They are
 * stored in the case, so they keep working without any AI.
 */
export function SearchTermsPane({ code, ready }: { code: string; ready: boolean }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const terms = useQuery({ queryKey: sgKeys.terms(code), queryFn: () => sgApi.terms(code), enabled: ready, retry: false });
  const remove = useMutation({
    mutationFn: (id: number) => sgApi.deleteTerm(code, id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: sgKeys.terms(code) });
      message.success("Search term removed.");
    },
    onError: (e: Error) => message.error(errorText(e, "search terms")),
  });
  const list = terms.data ?? [];
  return (
    <div className="sg-pane">
      <p className="an-pad an-note">
        Search terms let ordinary search find a record by another name (for example “site meeting” for an event). They are
        kept in this case and work without AI. Try them in <Link to={`/c/${encodeURIComponent(code)}/search`}>Search</Link>.
      </p>
      <PanelSection title="Terms" count={list.length}>
        {terms.isPending ? (
          <Skeleton active style={{ padding: 12 }} />
        ) : terms.isError ? (
          <p className="an-pad sg-error">{errorText(terms.error, "search terms")}</p>
        ) : list.length === 0 ? (
          <p className="an-pad an-none">No search terms yet.</p>
        ) : (
          <div className="mp-table sg-terms">
            <table aria-label="Search terms">
              <thead>
                <tr>
                  <th scope="col">Term</th>
                  <th scope="col">Finds</th>
                  <th scope="col">
                    <span className="sg-sr">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {list.map((t) => (
                  <tr key={t.id} data-term={t.term}>
                    <td>
                      <div className="mp-cell-title">{t.term}</div>
                      <div className="cl-meta">
                        {TERM_KINDS.find((k) => k.value === t.kind)?.label ?? t.kind}
                        {t.suggestion ? ` · from ${t.suggestion}` : ""}
                      </div>
                      {t.note && <div className="cl-meta">{t.note}</div>}
                    </td>
                    <td>
                      {t.target.href ? <RefLink to={t.target.href}>{t.target.label}</RefLink> : t.target.label}
                    </td>
                    <td className="sg-term-act">
                      <Popconfirm
                        title={`Remove “${t.term}”?`}
                        description="Search will no longer find the record by this term. The record itself is not changed."
                        okText="Remove"
                        onConfirm={() => remove.mutate(t.id)}
                      >
                        <Button size="small" type="text" icon={<DeleteOutlined aria-hidden />} aria-label={`Remove search term ${t.term}`} />
                      </Popconfirm>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </PanelSection>
      <PanelSection title="Add a search term">
        <AddTermForm code={code} ready={ready} />
      </PanelSection>
    </div>
  );
}

function AddTermForm({ code, ready }: { code: string; ready: boolean }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const ids = { term: useId(), target: useId(), note: useId() };
  const [term, setTerm] = useState("");
  const [kind, setKind] = useState<TermKind>("alias");
  const [targetKind, setTargetKind] = useState<TargetKind>("event");
  const [target, setTarget] = useState<string | undefined>();
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);

  const options = useQuery({
    queryKey: sgKeys.pickers(code, targetKind === "event" ? "events" : targetKind === "incident" ? "incidents" : "propositions"),
    queryFn: () =>
      targetKind === "event" ? pickerApi.events(code) : targetKind === "incident" ? pickerApi.incidents(code) : pickerApi.propositions(code),
    enabled: ready,
  });

  const add = useMutation({
    mutationFn: () => sgApi.addTerm(code, { term: term.trim(), kind, target: `${targetKind}:${target}`, note: note.trim() || undefined }),
    onSuccess: (t) => {
      message.success(`Added “${t.term}”.`);
      setTerm("");
      setNote("");
      setTarget(undefined);
      qc.invalidateQueries({ queryKey: sgKeys.terms(code) });
    },
    onError: (e: Error) => setError(errorText(e, "search terms")),
  });

  function submit() {
    if (!term.trim()) return setError("Type the term people will search for.");
    if (!target) return setError("Choose the record the term should find.");
    setError(null);
    add.mutate();
  }

  return (
    <div className="an-form sg-review" role="form" aria-label="Add a search term">
      <label className="sg-field">
        <span id={ids.term}>Term</span>
        <Input size="small" aria-labelledby={ids.term} value={term} maxLength={200} onChange={(e) => setTerm(e.target.value)} />
      </label>
      <Segmented size="small" aria-label="Kind of term" value={kind} onChange={(v) => setKind(v as TermKind)} options={TERM_KINDS} />
      <div className="sg-field">
        <span id={ids.target}>Finds</span>
        <Segmented
          size="small"
          aria-label="Kind of record"
          value={targetKind}
          onChange={(v) => {
            setTargetKind(v as TargetKind);
            setTarget(undefined);
          }}
          options={TARGET_KINDS}
        />
        <Select
          size="small"
          showSearch
          optionFilterProp="label"
          aria-label="Record the term finds"
          placeholder="Choose a record"
          loading={options.isPending}
          value={target}
          onChange={(v: string) => setTarget(v)}
          options={options.data ?? []}
          popupMatchSelectWidth
          style={{ width: "100%" }}
        />
      </div>
      <label className="sg-field">
        <span id={ids.note}>Note (optional)</span>
        <Input size="small" aria-labelledby={ids.note} value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
      </label>
      {error && (
        <p className="sg-error" role="alert">
          {error}
        </p>
      )}
      <div className="an-actions">
        <Button size="small" type="primary" loading={add.isPending} onClick={submit}>
          Add term
        </Button>
      </div>
    </div>
  );
}
