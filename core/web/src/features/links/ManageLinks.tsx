import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Modal, Popconfirm, Select } from "antd";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import type { Destination } from "./RecordLinks";

type RecordRow = Destination & { key: string; manual?: boolean };
type Records = { source: RecordRow; kinds: Record<string, string>; links: RecordRow[] };

const path = (code: string, source: string) =>
  `proceedings/${encodeURIComponent(code)}/record-links?source=${encodeURIComponent(source)}`;

export function connectionQuery(code: string, source?: string) {
  return {
    queryKey: ["record-links", code, source],
    queryFn: () => api<Records>(path(code, source!)),
    enabled: !!code && !!source, retry: false, gcTime: 0, staleTime: 0,
  };
}

export function ManageLinks({ code, source, startWith, close }: {
  code: string;
  source: string;
  /** The type of record offered first, e.g. "claim". */
  startWith?: string;
  close: () => void;
}) {
  const client = useQueryClient();
  const records = useQuery(connectionQuery(code, source));
  const [kind, setKind] = useState(startWith ?? (source.startsWith("evidence:") ? "person" : "evidence"));
  const [input, setInput] = useState("");
  const [term, setTerm] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setTerm(input.trim()), 220);
    return () => clearTimeout(timer);
  }, [input]);
  const found = useQuery({
    queryKey: ["record-options", code, source, kind, term],
    queryFn: () => api<RecordRow[]>(path(code, source) + "&" + new URLSearchParams({ kind, q: term })),
    enabled: !!records.data && input.trim() === term, retry: false, gcTime: 0,
  });
  const change = useMutation({
    mutationFn: ({ target, method }: { target: string; method: "POST" | "DELETE" }) =>
      api(path(code, source), { method, body: JSON.stringify({ target }) }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["notes", code] });
      return client.invalidateQueries({ queryKey: ["record-links", code] });
    },
  });
  const manual = records.data?.links.filter(d => d.manual) ?? [];
  return <Modal open title="Manage links" width={560} onCancel={close} closable={!change.isPending}
    mask={{ closable: !change.isPending }} keyboard={!change.isPending}
    footer={<Button onClick={close} disabled={change.isPending}>Done</Button>}>
    <div className="record-manager">
      <strong>{records.data?.source.title}</strong>
      <p>Link records in this case. Removing a manual link leaves both records and their citations intact.</p>
      {(kind === "review" || source.startsWith("review:")) &&
        <Alert type="info" title="Private import links stay on this device and are visible only to you. Linking does not file evidence." />}
      {records.isError ? <Alert type="error" title="This record is unavailable." /> : <>
        <div className="record-search">
          <Select aria-label="Record type" value={kind} onChange={value => { setKind(value); setInput(""); }}
            options={Object.entries(records.data?.kinds ?? {}).map(([value, label]) => ({ value, label }))} />
          <Input allowClear placeholder="Search by name or reference" value={input} maxLength={150}
            onChange={e => setInput(e.target.value)} />
        </div>
        <div className="record-options">
          {found.isError ? <Alert type="error" title="Unable to load records." /> : found.isPending || input.trim() !== term
            ? "Finding records…" : !found.data.length ? "No matching records." : found.data.slice(0, 30).map(row =>
            <div className="record-option" key={row.key}>
              <span>{row.title} <small>{row.reference}</small></span>
              {manual.some(d => d.key === row.key) ? <span>Linked</span> :
                <Button size="small" disabled={change.isPending}
                  onClick={() => change.mutate({ target: row.key, method: "POST" })}>Link</Button>}
            </div>)}
          {(found.data?.length ?? 0) > 30 && <p>Showing the first 30. Narrow your search for more results.</p>}
        </div>
        {change.error && <Alert type="error" title={change.error.message} />}
        <strong>Manual links</strong>
        {!manual.length && <span>No manual links yet.</span>}
        <div className="record-options">
          {manual.map(row => <div className="record-option" key={row.key}>
            <RefLink to={row.url} onClick={close}>{row.title} <small>{row.group} {row.reference}</small></RefLink>
            <Popconfirm title="Remove this link from both records?" okText="Remove link"
              onConfirm={() => change.mutate({ target: row.key, method: "DELETE" })}>
              <Button size="small" disabled={change.isPending}>Unlink</Button>
            </Popconfirm>
          </div>)}
        </div>
      </>}
    </div>
  </Modal>;
}
