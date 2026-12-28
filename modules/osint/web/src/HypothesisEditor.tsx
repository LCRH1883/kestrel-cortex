import { useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure, FormActions } from "./controls";
import { submit } from "./data";
import { ChangedFinding, FindingEvidence } from "./HypothesisEvidence";
import {
  assessmentRoles, hypothesesKey, hypothesesPath, hypothesisStatuses, hypothesisUrl, loadHypothesis,
  type Assessment, type FindingOption, type HypothesisDetail,
} from "./hypothesisData";
import { analysisUrl } from "./reportData";

interface DraftLink {
  findingId: number;
  role: Assessment["role"] | "";
  note: string;
  originalToken?: string;
  reviewedToken?: string;
}
function draftLink(finding: FindingOption, saved?: Assessment): DraftLink {
  return {
    findingId: finding.id, role: saved?.role ?? "", note: saved?.note ?? "",
    originalToken: saved?.changed ? undefined : finding.token,
  };
}

interface EditorProps { id: number; selected?: number; seed?: number; compare?: number }
interface FormProps extends EditorProps {
  row?: HypothesisDetail;
  options: FindingOption[];
  checking: boolean;
}

function HypothesisForm({ id, row, seed, compare, options, checking }: FormProps) {
  const navigate = useNavigate();
  const cache = useQueryClient();
  const request = useRef<{ body: string; id: string } | null>(null);
  // Retain the loaded revision across focus refetches. A concurrently saved edit must not be overwritten.
  const [revision] = useState(row?.revision);
  const [links, setLinks] = useState<DraftLink[]>(() => row ? row.links.map(link => draftLink(link.finding, link))
    : options.filter(f => f.id === seed).map(f => draftLink(f)));
  const findings = new Map(options.map(f => [f.id, f]));
  const available = options.filter(f => !links.some(link => link.findingId === f.id));
  const close = () => navigate(hypothesisUrl(id, row?.id, compare), { replace: true });
  const save = useMutation({
    mutationFn: (fields: object) => row
      ? submit<HypothesisDetail>(`${hypothesesPath(id)}/${row.id}`, "PATCH", fields)
      : submit<HypothesisDetail>(hypothesesPath(id), "POST", fields),
    onSuccess: saved => {
      navigate(hypothesisUrl(id, saved.id, compare), { replace: true });
      void cache.invalidateQueries({ queryKey: ["investigations", id] });
    },
  });
  function add(findingId: number) {
    const option = available.find(f => f.id === findingId);
    if (option) setLinks([...links, draftLink(option, row?.links.find(link => link.finding_id === findingId))]);
  }
  function change(target: DraftLink, update: Partial<DraftLink>) {
    setLinks(links.map(link => link === target ? { ...link, ...update } : link));
  }
  const unavailable = links.some(link => !findings.has(link.findingId));
  const stale = revision !== row?.revision;
  const busy = checking || save.isPending;
  function store(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || stale || unavailable) return;
    const fields = {
      ...Object.fromEntries(new FormData(event.currentTarget)),
      links: links.map(link => ({ finding_id: link.findingId, role: link.role, note: link.note,
        token: link.originalToken === findings.get(link.findingId)?.token ? link.originalToken : link.reviewedToken })),
    };
    if (row) {
      save.mutate({ ...fields, revision });
      return;
    }
    const body = JSON.stringify(fields);
    if (request.current?.body !== body) request.current = { body, id: crypto.randomUUID() };
    save.mutate({ ...fields, request_id: request.current.id });
  }
  return <form onSubmit={store} className="hypothesis-editor">
    <label>Hypothesis title<input autoFocus name="title" required maxLength={240} defaultValue={row?.title}
      placeholder="What could explain the findings?" /></label>
    <div className="hypothesis-fields">
      <label>Status<select name="status" defaultValue={row?.status ?? "open"}>
        {Object.entries(hypothesisStatuses).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
      </select></label>
      <label>Confidence<select name="confidence" defaultValue={row?.confidence ?? "unassessed"}>
        <option value="unassessed">Unassessed</option><option value="low">Low</option>
        <option value="medium">Medium</option><option value="high">High</option>
      </select></label>
    </div>
    <label>Rationale<textarea name="rationale" rows={3} maxLength={4000} defaultValue={row?.rationale}
      placeholder="What led to this assessment?" /></label>
    <label>Open questions<textarea name="gaps" rows={2} maxLength={2000} defaultValue={row?.gaps}
      placeholder="What evidence is missing or would change your view?" /></label>
    <div className="section-heading"><h2>Finding assessments</h2>
      <RefLink newTab to={analysisUrl(id, "findings") + "&new=1"}>New finding in another tab</RefLink>
    </div>
    {!options.length && <p className="metadata">You can save this explanation now and assess findings later.</p>}
    {links.map((link, index) => {
      const finding = findings.get(link.findingId);
      const prior = row?.links.find(item => item.finding_id === link.findingId);
      return <fieldset className="hypothesis-assessment" key={link.findingId}>
        <legend>Assessment {index + 1}</legend>
        {finding ? <>
          <div>
            <FindingEvidence id={id} finding={finding} newTab />
            {prior && <ChangedFinding id={id} link={prior} newTab />}
          </div>
          <div>
            <label>Effect on this hypothesis<select required value={link.role}
              onChange={event => change(link, { role: event.target.value as DraftLink["role"] })}>
              <option value="">Choose an assessment</option>
              {Object.entries(assessmentRoles).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
            </select></label>
            <label>Assessment note<textarea rows={2} maxLength={1000} value={link.note}
              onChange={event => change(link, { note: event.target.value })} /></label>
            {link.originalToken !== finding.token && <label className="check-line">
              <input type="checkbox" required checked={link.reviewedToken === finding.token}
                onChange={event => change(link, { reviewedToken: event.target.checked ? finding.token : undefined })} />
              I reviewed the changed finding and its current sources
            </label>}
          </div>
        </> : <p role="alert">This finding is unavailable.</p>}
        <button className="quiet" type="button" onClick={() => setLinks(links.filter(item => item !== link))}>
          Remove assessment
        </button>
      </fieldset>;
    })}
    {links.length >= 40 ? <p>Up to 40 findings can be assessed per hypothesis.</p> :
      available.length > 0 && <label>Add a finding<select value="" onChange={event => add(Number(event.target.value))}>
        <option value="">Choose a finding</option>
        {available.map(f => <option key={f.id} value={f.id}>{f.title} · #{f.id}</option>)}
      </select></label>}
    {save.isError && <Failure error={save.error} />}
    {stale && <p className="failure" role="alert">Someone updated this hypothesis. Reopen it to review their changes.</p>}
    {busy || stale || unavailable ? <footer className="form-actions">
      {busy && <span role="status">{save.isPending ? "Saving…" : "Checking findings…"}</span>}
      <button type="button" className="secondary" disabled={save.isPending} onClick={close}>Cancel</button>
    </footer> : <FormActions busy={busy} close={close} action="Save hypothesis" />}
  </form>;
}

export function HypothesisEditor(props: EditorProps) {
  const { id, selected, seed } = props;
  const source = useQuery({
    queryKey: [...hypothesesKey(id), "edit", selected, seed], gcTime: 0, refetchOnWindowFocus: "always",
    queryFn: async ({ signal }) => {
      const [row, { findings }] = await Promise.all([
        selected === undefined ? undefined : loadHypothesis(id, selected, signal),
        api<{ findings: FindingOption[] }>(hypothesesPath(id) + "/choices", { signal }),
      ]);
      if (seed !== undefined && !findings.some(f => f.id === seed)) throw new Error("The selected finding is unavailable.");
      if (row?.links.some(link => !findings.some(f => f.id === link.finding_id && f.token === link.finding.token))) {
        throw new Error("A finding changed while loading. Check the current assessment before editing.");
      }
      return { row, findings };
    },
  });
  if (source.isError) return <Failure error={source.error} retry={() => void source.refetch()} />;
  if (!source.data) return <p role="status">Loading findings…</p>;
  return <HypothesisForm {...props} row={source.data.row} options={source.data.findings} checking={source.isFetching} />;
}
