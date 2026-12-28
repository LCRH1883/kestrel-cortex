import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Failure } from "./controls";
import { entityLabel, loadEntities } from "./entityData";
import { PageButtons } from "./PageButtons";

export function EntitySearch({ id, label, value, onChange, omit }: { id: number; label: string; value: number; onChange: (id: number) => void; omit?: number }) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const rows = useQuery({ queryKey: ["investigations", id, "entities", "list", search, page], queryFn: ({ signal }) => loadEntities(id, search, page, signal) });
  const options = rows.isSuccess ? rows.data.entities.filter(e => e.id !== omit) : [];
  return <div className="entity-search"><label>Search {label.toLowerCase()}<input type="search" value={search} maxLength={240} placeholder="Name, alias or identifier"
    onChange={e => { setSearch(e.target.value); setPage(1); }} /></label>
    <label>{label}<select value={value} disabled={!rows.isSuccess} onChange={e => onChange(Number(e.target.value))}>
      <option value="0">Choose an entity</option>
      {value > 0 && !options.some(e => e.id === value) && <option value={value}>Selected record #{value}</option>}
      {options.map(e => <option key={e.id} value={e.id}>{entityLabel(e)}</option>)}
    </select></label>
    {rows.isError && <Failure error={rows.error} retry={() => void rows.refetch()} />}
    {rows.isSuccess && <PageButtons page={page} size={rows.data.page_size} total={rows.data.total} onChange={setPage} label={label} />}
  </div>;
}
