import { useQuery } from "@tanstack/react-query";
import { Radio, Select } from "antd";
import type { ClaimRow, Proceeding } from "@caseorg/api-client/api";
import { ColumnChooser } from "@caseorg/ui/lists/ColumnChooser";
import type { GridLayout } from "@caseorg/ui/lists/gridColumns";
import { groupsApi, groupsQueryKey, writePartyFilters, type PartySelection } from "@caseorg/ui/parties/api";
import { PartySelectionSelect } from "@caseorg/ui/parties/PartySelections";
import { COLUMNS } from "./gridModel";
import type { CompareMode } from "./types";
import { DisplayGroup, DisplayMenu, PillPopover } from "./viewBar";

export type Mode = "case" | "claim" | "person";
export type Archived = "hide" | "include" | "only";
type Update = (next: Record<string, string | undefined>) => void;

/** "Events for: Case ⌄": the whole case, one allegation, or the events people took part in. */
export function EventsFor({ code, mode, claim, claims, people, parties, params, setParams, update }: {
  code: string;
  mode: Mode;
  claim?: string;
  claims: ClaimRow[];
  /** Everyone the case's events name, with their role. */
  people: { id: number; name: string }[];
  parties: PartySelection;
  params: URLSearchParams;
  setParams: (next: URLSearchParams) => void;
  update: Update;
}) {
  const groups = useQuery({ queryKey: groupsQueryKey(code), queryFn: () => groupsApi.list(code), enabled: mode === "person" });
  const names = [
    ...parties.party_ids.map((id) => people.find((p) => p.id === id)?.name ?? `#${id}`),
    ...parties.group_ids.map((id) => (groups.data ?? []).find((g) => g.id === id)?.name ?? `group #${id}`),
  ];
  const value = mode === "claim" ? (claim ? `Claim ${claim}` : "Claim") : mode === "person" ? names.join(", ") || "Person" : "Case";
  return (
    <PillPopover label="Events for" value={value}>
      <DisplayGroup title="Events for">
        <Radio.Group
          aria-label="Timeline view"
          value={mode}
          onChange={(e) => update({ view: e.target.value as string, claim: undefined, party: undefined, party_group: undefined, event: undefined })}
          options={[
            { value: "case", label: "Case" },
            { value: "claim", label: "Claim" },
            { value: "person", label: "Person" },
          ]}
        />
        {mode === "claim" && (
          <Select
            showSearch
            aria-label="Allegation"
            placeholder="Choose an allegation"
            value={claim}
            optionFilterProp="label"
            onChange={(v) => update({ claim: v })}
            options={claims.map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
          />
        )}
        {mode === "person" && (
          <PartySelectionSelect
            label="Filter by people or groups"
            placeholder="Choose people or groups"
            parties={people}
            groups={groups.data ?? []}
            includeRemoved
            value={parties}
            onChange={(next) => {
              const q = writePartyFilters(params, next);
              q.delete("event");
              setParams(q);
            }}
          />
        )}
      </DisplayGroup>
    </PillPopover>
  );
}

/** The list's Display menu: compared cases, archived events, row height and columns. */
export function ListDisplay({ code, others, compare, compareMode, archived, onArchived, layout, onLayout, aside, update }: {
  code: string;
  others: Proceeding[];
  compare: string[];
  compareMode: CompareMode;
  archived: Archived;
  onArchived: (next: Archived) => void;
  layout: GridLayout;
  onLayout: (next: GridLayout) => void;
  /** Chosen columns left out for lack of room. */
  aside: string[];
  update: Update;
}) {
  const hidden = COLUMNS.filter((c) => aside.includes(c.key)).map((c) => c.title);
  return (
    <DisplayMenu on={compare.length > 0 || archived !== "hide"}>
      <DisplayGroup title="Compare with cases" note={!compare.length ? undefined : compareMode === "strict"
        ? `Only what ${code} may see is shown; other cases only add their badges.`
        : "A shared event shows once, with a badge for each case that links it. Nothing shows in a case that may not see its source."}>
        <Select
          mode="multiple"
          aria-label="Compare with cases"
          placeholder="Only this case"
          value={compare}
          onChange={(v: string[]) => update({ compare: v.join(",") || undefined })}
          options={others.map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` }))}
        />
        {compare.length > 0 && (
          <Radio.Group
            aria-label="What to show when comparing"
            value={compareMode}
            onChange={(e) => update({ mode: e.target.value === "strict" ? "strict" : undefined })}
            options={[
              { value: "all", label: "Everything each case sees" },
              { value: "strict", label: `Only what ${code} sees` },
            ]}
          />
        )}
      </DisplayGroup>
      <DisplayGroup title="Archived events" note="Archived and merged events are kept and can be restored.">
        <Radio.Group
          aria-label="Archived events"
          value={archived}
          onChange={(e) => onArchived(e.target.value as Archived)}
          options={[
            { value: "hide", label: "Hide" },
            { value: "include", label: "Show" },
            { value: "only", label: "Only archived" },
          ]}
        />
      </DisplayGroup>
      <DisplayGroup title="Row height">
        <Radio.Group
          aria-label="Row height"
          value={layout.density}
          onChange={(e) => onLayout({ ...layout, density: e.target.value as GridLayout["density"] })}
          options={[{ value: "comfortable", label: "Comfortable" }, { value: "compact", label: "Compact" }]}
        />
      </DisplayGroup>
      <DisplayGroup title="Columns" note={hidden.length ? `No room now for: ${hidden.join(", ")}. They come back in a wider window.` : undefined}>
        <ColumnChooser defs={COLUMNS} layout={layout} onChange={onLayout} listName={`${code} chronology`} />
      </DisplayGroup>
    </DisplayMenu>
  );
}
