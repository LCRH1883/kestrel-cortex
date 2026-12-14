import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Select, Space } from "antd";
import { useEffect, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import "./people.css";
import { peopleApi, type PersonBrief, type PersonKind, type SimilarPerson } from "./api";

/**
 * Choose a recorded person or organization, or record a new one by typing its name.
 * When ``caseCode`` is provided, searches and similar-name checks stay inside that case by default;
 * the user can tick "Include people from other cases" to explicitly link someone from another case.
 */
export function PersonPicker({
  value,
  onChange,
  kind,
  caseCode,
  placeholder,
  id,
}: {
  value?: PersonBrief | null;
  onChange: (p: PersonBrief | null) => void;
  /** Limit to people or to organizations, and record new ones as that kind. */
  kind?: PersonKind;
  /** Scope search and duplicate checks to this case by default. */
  caseCode?: string;
  placeholder?: string;
  id?: string;
}) {
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  const [newKind, setNewKind] = useState<PersonKind>(kind ?? "person");
  const [includeOther, setIncludeOther] = useState(false);
  const [candidates, setCandidates] = useState<SimilarPerson[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const scopeProceeding = caseCode && !includeOther ? caseCode : undefined;

  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(search.trim()), 250);
    return () => window.clearTimeout(t);
  }, [search]);

  const results = useQuery({
    queryKey: ["people-search", debounced, kind, scopeProceeding ?? "all"],
    queryFn: () => peopleApi.search(debounced, kind, scopeProceeding),
    enabled: debounced.length >= 2,
  });

  const [pendingName, setPendingName] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: ({ name, createNew }: { name: string; createNew: boolean }) =>
      peopleApi.create({
        name,
        kind: kind ?? newKind,
        proceeding: scopeProceeding,
        create_new: createNew,
      }),
    onSuccess: (p) => {
      setCandidates(null);
      setPendingName(null);
      onChange(p);
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 409 && Array.isArray(err.data?.candidates)) {
        setCandidates(err.data.candidates as SimilarPerson[]);
        return;
      }
      setError(err instanceof ApiError ? err.message : "Could not record the name.");
    },
  });

  const found = results.data ?? [];
  const typed = search.trim();
  const options = [
    ...found.map((p) => ({
      value: p.party_id,
      label: `${p.name}${p.kind === "organization" ? " · Organization" : ""}`,
    })),
    ...(typed.length >= 2 && !found.some((p) => p.name.toLowerCase() === typed.toLowerCase())
      ? [{ value: -1, label: `Add “${typed}” as a new ${(kind ?? newKind) === "organization" ? "organization" : "person"}…` }]
      : []),
  ];
  if (value && !options.some((o) => o.value === value.party_id)) {
    options.unshift({ value: value.party_id, label: value.name });
  }

  return (
    <div>
      <Space.Compact style={{ width: "100%" }}>
        <Select<number>
          id={id}
          showSearch
          allowClear
          filterOption={false}
          style={{ width: "100%" }}
          placeholder={placeholder ?? "Type a name"}
          value={value?.party_id}
          searchValue={search}
          onSearch={(s) => {
            setSearch(s);
            setCandidates(null);
            setError(null);
          }}
          onClear={() => onChange(null)}
          onChange={(v) => {
            if (v === -1) {
              setPendingName(typed);
              create.mutate({ name: typed, createNew: false });
              return;
            }
            const p = found.find((x) => x.party_id === v) ?? (value?.party_id === v ? value : null);
            onChange(p ?? null);
          }}
          notFoundContent={debounced.length >= 2 && results.isFetching ? "Searching…" : null}
          options={options}
        />
        {!kind && (
          <Select<PersonKind>
            aria-label="New entry is a"
            style={{ width: 150 }}
            value={newKind}
            onChange={setNewKind}
            options={[
              { value: "person", label: "Person" },
              { value: "organization", label: "Organization" },
            ]}
          />
        )}
      </Space.Compact>
      {caseCode && (
        <Checkbox
          checked={includeOther}
          onChange={(e) => {
            setIncludeOther(e.target.checked);
            setCandidates(null);
          }}
          style={{ marginTop: 4, fontSize: 12 }}
        >
          Include people from other cases
        </Checkbox>
      )}
      {error && <Alert type="error" showIcon message={error} style={{ marginTop: 6 }} />}
      {candidates && candidates.length > 0 && (
        <div className="people-similar" role="status" style={{ marginTop: 6 }}>
          <strong>Already recorded with a similar name</strong>
          <ul>
            {candidates.map((c) => (
              <li key={c.party_id}>
                <span>
                  {c.name}
                  <span className="muted"> · {c.kind === "organization" ? "Organization" : "Person"}</span>
                </span>
                <Button
                  size="small"
                  onClick={() => {
                    setCandidates(null);
                    setPendingName(null);
                    onChange(c);
                  }}
                >
                  Use this one
                </Button>
              </li>
            ))}
          </ul>
          <Button size="small" type="link" style={{ padding: 0 }} loading={create.isPending} onClick={() => pendingName && create.mutate({ name: pendingName, createNew: true })}>
            None of these: add “{pendingName}” as new
          </Button>
        </div>
      )}
    </div>
  );
}
