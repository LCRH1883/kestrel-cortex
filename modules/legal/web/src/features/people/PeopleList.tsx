import { Input, Select, Skeleton } from "antd";
import { useEffect, useId, useState, type ReactNode } from "react";
import { ListRow } from "@caseorg/ui/shell/parts";
import type { PeopleAcross, PeopleFilter } from "./api";
import { caseRoleSummary, plural } from "./words";

const KINDS = [
  { value: "person", label: "People" },
  { value: "organization", label: "Organizations" },
];

/** Left panel of the People page: search, filters, and people in this case. */
export function PeopleList({
  caseCode,
  data,
  options,
  loading,
  filter,
  onFilter,
  selectedId,
  onSelect,
}: {
  caseCode?: string;
  data: PeopleAcross | undefined;
  /** The roles and sides there are to choose from (from the unfiltered list). */
  options: PeopleAcross | undefined;
  loading: boolean;
  filter: PeopleFilter;
  onFilter: (change: Partial<PeopleFilter>) => void;
  selectedId?: number;
  onSelect: (id: number) => void;
}) {
  const [q, setQ] = useState(filter.q);
  useEffect(() => setQ(filter.q), [filter.q]);
  useEffect(() => {
    if (q.trim() === filter.q) return;
    const t = setTimeout(() => onFilter({ q: q.trim() }), 250);
    return () => clearTimeout(t);
  }, [q]); // eslint-disable-line react-hooks/exhaustive-deps

  const people = data?.people ?? [];
  const filtered = Boolean(filter.q || filter.role || filter.side || filter.kind || (!caseCode && filter.case));
  const pick = (name: keyof PeopleFilter, label: string, all: string, choices: { value: string; label: string }[]) => (
    <Field label={label}>
      {(id) => (
        <Select
          id={id}
          size="small"
          value={filter[name]}
          onChange={(value) => onFilter({ [name]: value })}
          options={[{ value: "", label: all }, ...choices]}
          popupMatchSelectWidth={false}
          style={{ width: "100%" }}
        />
      )}
    </Field>
  );

  return (
    <div className="pw-left">
      <div className="pw-filters" role="search" aria-label="Find people">
        <Field label="Search">
          {(id) => (
            <Input
              id={id}
              size="small"
              allowClear
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Name, number, email or alias"
            />
          )}
        </Field>
        {!caseCode &&
          pick("case", "Case", "All cases", (options?.cases ?? []).map((c) => ({ value: c.code, label: c.label })))}
        {pick("role", "Role", "Any role", options?.roles ?? [])}
        {pick("side", "Side", "Any side", options?.sides ?? [])}
        {pick("kind", "Kind", "People and organizations", KINDS)}
      </div>
      <p className="pw-count" aria-live="polite">
        {loading ? "Loading…" : `${plural(people.length, "record")}${filtered ? " found" : ""}`}
        {filtered && (
          <>
            {" · "}
            <button
              type="button"
              className="pw-linkbtn"
              onClick={() => onFilter({ q: "", ...(caseCode ? {} : { case: "" }), role: "", side: "", kind: "" })}
            >
              Clear filters
            </button>
          </>
        )}
      </p>
      <div className="pw-rows">
        {loading && <Skeleton active paragraph={{ rows: 4 }} style={{ padding: "0 12px" }} />}
        {!loading && people.length === 0 && (
          <p className="pw-empty">
            {filtered
              ? "Nobody matches. Merged records are found under the record that was kept."
              : "Nobody in this case yet. Add a party, lawyer, witness or other person to this case."}
          </p>
        )}
        {people.map((p) => (
          <ListRow
            key={p.party_id}
            selected={p.party_id === selectedId}
            title={p.name}
            meta={p.kind === "organization" ? "Organization" : undefined}
            secondary={caseRoleSummary(p.roles, caseCode || filter.case || undefined)}
            onClick={() => onSelect(p.party_id)}
          />
        ))}
      </div>
    </div>
  );
}

/** A control with its visible label. */
function Field({ label, children }: { label: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div className="pw-field">
      <label htmlFor={id}>{label}</label>
      {children(id)}
    </div>
  );
}
