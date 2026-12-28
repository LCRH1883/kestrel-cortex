import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, InputNumber, Select } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

const statuses = { undecided: "Undecided", disputed: "Disputed", admitted: "Admitted / marked", excluded: "Excluded" };
type Status = keyof typeof statuses;
type Row = { id: number; available: false } | {
  id: number; available: true; status: Status; source_label: string; source_version: number;
  pinpoint: string; recorded_by: string; recorded_at: string;
};

export function AdmissibilitySection({ code, label }: { code: string; label: string }) {
  const qc = useQueryClient();
  const key = ["admissibility", code, label];
  const path = `proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/admissibility`;
  const history = useQuery({ queryKey: key, queryFn: () => api<Row[]>(path) });
  const [editing, setEditing] = useState(false);
  const [status, setStatus] = useState<Status>("undecided");
  const [source, setSource] = useState("");
  const [version, setVersion] = useState<number | null>(1);
  const [pinpoint, setPinpoint] = useState("");
  const [previous, setPrevious] = useState<number | null>(null);
  const latest = history.data?.[0];
  const save = useMutation({
    mutationFn: () => api<Row[]>(path, { method: "POST", body: JSON.stringify({
      status, source_label: source.trim(), source_version: version, pinpoint: pinpoint.trim(), previous,
    }) }),
    onSuccess: rows => { qc.setQueryData(key, rows); setEditing(false); },
    onError: () => { void qc.invalidateQueries({ queryKey: key }); },
  });
  return <PanelSection title="Admissibility">
    {history.isError ? <Alert type="error" title={history.error.message} /> : history.isPending ? "Loading…" : <>
      <p>{latest ? latest.available ? statuses[latest.status] : "Supporting source unavailable" : "Undecided"}</p>
      {!!history.data?.length && <details><summary>Decision history</summary><ol>{history.data.map(row =>
        <li key={row.id}>{row.available ? <>
          {statuses[row.status]} · <RefLink to={readerUrl(code, row.source_label, row.source_version)}>
            {row.source_label} v{row.source_version}
          </RefLink> {row.pinpoint} · {row.recorded_by} · {formatDateTime(row.recorded_at)}
        </> : "Supporting source unavailable"}</li>)}</ol></details>}
      {editing ? <div className="prd-pad">
        <label>Status <Select aria-label="Admissibility status" value={status} onChange={setStatus}
          options={Object.entries(statuses).map(([value, text]) => ({ value, label: text }))} /></label>
        <label>Supporting document label <Input value={source} placeholder="EV-0001" onChange={e => setSource(e.target.value)} /></label>
        <label>Source version <InputNumber min={1} precision={0} value={version} onChange={setVersion} /></label>
        <label>Page or passage (optional) <Input value={pinpoint} maxLength={160} onChange={e => setPinpoint(e.target.value)} /></label>
        <Button size="small" loading={save.isPending} disabled={!source.trim() || !version} onClick={() => save.mutate()}>Save decision</Button>
        <Button size="small" disabled={save.isPending} onClick={() => setEditing(false)}>Cancel</Button>
        {save.isError && <Alert type="error" title={save.error.message} />}
      </div> : <Button size="small" onClick={() => {
        setStatus(latest?.available ? latest.status : "undecided"); setPrevious(latest?.id ?? null);
        setSource(""); setVersion(1); setPinpoint(""); save.reset(); setEditing(true);
      }}>Record decision</Button>}
    </>}
  </PanelSection>;
}
