import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { SearchOutlined } from "@caseorg/ui/icons";
import { resultKinds, searchUrl } from "./explorerData";
import "./explorer.css";

export function InvestigationSearch({ id, across = false, detailed = false, query = "", kind = "" }: {
  id: number; across?: boolean; detailed?: boolean; query?: string; kind?: string;
}) {
  const navigate = useNavigate();
  const [value, setValue] = useState(query);
  const [category, setCategory] = useState(kind);
  function submit(event: FormEvent) {
    event.preventDefault();
    if (value.trim()) navigate(searchUrl(id, value.trim(), category) + (across ? "&scope=all" : ""));
  }
  return <form className="investigation-search" role="search" aria-label="Investigation search" onSubmit={submit}>
    <div className="explorer-input">
      <SearchOutlined />
      <input id="investigation-search" autoFocus={detailed} type="search" aria-label={across ? "Search all investigations" : "Search investigation"}
        placeholder={across ? "Search all investigations" : "Search this investigation"} maxLength={160} autoComplete="off"
        required value={value} onChange={e => setValue(e.target.value)} />
      {!detailed && !value && <kbd>{/Mac|iPhone|iPad/.test(navigator.platform) ? "⌘ K" : "Ctrl K"}</kbd>}
    </div>
    {detailed && <select aria-label="Search in" value={category} onChange={e => setCategory(e.target.value)}>
      <option value="">All records</option>
      {Object.entries(resultKinds).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select>}
    <button className={detailed ? "primary" : "secondary"} disabled={!value.trim()}>Search</button>
  </form>;
}
