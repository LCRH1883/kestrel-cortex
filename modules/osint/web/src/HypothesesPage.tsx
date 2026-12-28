import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, apiDelete } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Empty, Failure } from "./controls";
import { displayDate, investigationUrl, type Investigation } from "./data";
import { HypothesisEditor } from "./HypothesisEditor";
import { ChangedFinding, FindingEvidence } from "./HypothesisEvidence";
import { comparisonRows } from "./HypothesisMatrix";
import {
  assessmentRoles, hypothesesKey, hypothesesPath, hypothesisStatuses, hypothesisUrl, loadHypothesis,
  newHypothesisUrl, type Hypothesis, type HypothesisDetail,
} from "./hypothesisData";
import { analysisUrl } from "./reportData";
import { AnalysisTabs } from "./SectionTabs";
import "./hypotheses.css";

function Overview({ row }: { row: Hypothesis }) {
  return <div className="hypothesis-summary">
    <span>{hypothesisStatuses[row.status]} · Confidence {row.confidence}</span>
    <span>{row.counts.supports} supporting · {row.counts.contradicts} contradicting · {row.counts.qualifies} qualifying</span>
    {row.changed && <strong>Review changed findings</strong>}
  </div>;
}

function HypothesisList({ id, rows }: { id: number; rows: Hypothesis[] }) {
  if (!rows.length) return <Empty title="No hypotheses yet">
    Start with a possible explanation. Add findings as you go, then compare it with an alternative.
  </Empty>;
  return <ul className="hypothesis-list">{rows.map(row => <li key={row.id}>
    <div className="section-heading">
      <h2><RefLink to={hypothesisUrl(id, row.id)}>{row.title}</RefLink></h2>
      <time className="row-meta" dateTime={row.updated_at}>Updated {displayDate(row.updated_at)}</time>
    </div>
    <Overview row={row} />
    {row.gaps && <p className="hypothesis-gap">Open questions · {row.gaps}</p>}
  </li>)}</ul>;
}

function Explanation({ id, row, compare }: { id: number; row: HypothesisDetail; compare?: number }) {
  const [confirm, setConfirm] = useState(false);
  const navigate = useNavigate();
  const cache = useQueryClient();
  const retract = useMutation({
    mutationFn: () => apiDelete(`${hypothesesPath(id)}/${row.id}?revision=${row.revision}`),
    onSuccess: () => {
      navigate(hypothesisUrl(id, compare), { replace: true });
      void cache.invalidateQueries({ queryKey: ["investigations", id] });
    },
  });
  return <section className="hypothesis-explanation">
    <h2><RefLink to={hypothesisUrl(id, row.id)}>{row.title}</RefLink></h2>
    <Overview row={row} />
    {row.rationale && <><h3>Rationale</h3><p className="preserve">{row.rationale}</p></>}
    {row.gaps && <><h3>Open questions</h3><p className="preserve">{row.gaps}</p></>}
    <div className="compact-actions">
      <button className="secondary" onClick={() => navigate(hypothesisUrl(id, row.id, compare) + "&edit=1")}>Edit hypothesis</button>
      <button className="quiet" onClick={() => setConfirm(true)}>Retract</button>
    </div>
    {confirm && <Dialog title="Retract hypothesis?" close={() => setConfirm(false)} busy={retract.isPending}>
      <p>Remove “{row.title}” from this investigation? Its findings and original evidence will remain available.</p>
      {retract.isError && <Failure error={retract.error} />}
      <footer className="form-actions">
        <button className="secondary" onClick={() => setConfirm(false)} disabled={retract.isPending}>Cancel</button>
        <button className="danger" onClick={() => retract.mutate()} disabled={retract.isPending}>Retract hypothesis</button>
      </footer>
    </Dialog>}
  </section>;
}

function Review({ id, rows, selected, compare }: {
  id: number; rows: Hypothesis[]; selected: number; compare?: number;
}) {
  const navigate = useNavigate();
  const details = useQuery({
    queryKey: [...hypothesesKey(id), "review", selected, compare], gcTime: 0, refetchOnWindowFocus: "always",
    queryFn: ({ signal }) => Promise.all((compare ? [selected, compare] : [selected]).map(key => loadHypothesis(id, key, signal))),
  });
  const alternatives = rows.filter(row => row.id !== selected);
  const items = details.data;
  const matrix = items && comparisonRows(items);
  return <>
    {alternatives.length > 0 && <label className="hypothesis-compare">Compare with
      <select value={compare ?? ""} onChange={event => navigate(hypothesisUrl(id, selected, Number(event.target.value)))}>
        <option value="">View one hypothesis</option>
        {alternatives.map(item => <option key={item.id} value={item.id}>{item.title} · #{item.id}</option>)}
      </select>
    </label>}
    {details.isError ? <Failure error={details.error} retry={() => void details.refetch()} /> :
      !items || details.isFetching ? <p role="status">Checking original evidence…</p> :
      !matrix ? <Failure error={new Error("A finding changed during comparison. Reload both hypotheses.")}
        retry={() => void details.refetch()} /> : <>
        <div className="hypothesis-profiles">{items.map((row, index) =>
          <Explanation key={row.id} id={id} row={row} compare={items[1 - index]?.id} />)}</div>
        {matrix.length ? <table className="records-table hypothesis-matrix">
          <caption>Finding assessments</caption>
          <thead><tr><th scope="col">Finding and original evidence</th>
            {items.map(row => <th key={row.id} scope="col"><RefLink to={hypothesisUrl(id, row.id)}>{row.title}</RefLink></th>)}
          </tr></thead>
          <tbody>{matrix.map(({ finding, assessments }) => <tr key={finding.id}>
            <th scope="row"><FindingEvidence id={id} finding={finding} /></th>
            {assessments.map((link, index) => <td key={items[index].id}>
              <span className="hypothesis-column"><RefLink to={hypothesisUrl(id, items[index].id)}>{items[index].title}</RefLink></span>
              {link ? <>
                <strong className={`hypothesis-role ${link.role}`}>{assessmentRoles[link.role]}</strong>
                {link.note && <p className="preserve">{link.note}</p>}
                <ChangedFinding id={id} link={link} />
              </> : <span className="muted">Not assessed</span>}
            </td>)}
          </tr>)}</tbody>
        </table> : <Empty title="No findings assessed">
          Edit a hypothesis to link evidence or <RefLink to={analysisUrl(id, "findings") + "&new=1"}>record a finding</RefLink>.
        </Empty>}
      </>}
  </>;
}

function Browse({ id, selected, compare }: { id: number; selected?: number; compare?: number }) {
  const list = useQuery({
    queryKey: [...hypothesesKey(id), "list"], gcTime: 0, refetchOnWindowFocus: "always",
    queryFn: async ({ signal }) => (await api<{ hypotheses: Hypothesis[] }>(hypothesesPath(id), { signal })).hypotheses,
  });
  if (list.isError) return <Failure error={list.error} retry={() => void list.refetch()} />;
  if (!list.data || list.isFetching) return <p role="status">Loading hypotheses…</p>;
  if (selected === undefined) return <HypothesisList id={id} rows={list.data} />;
  if (!list.data.some(row => row.id === selected)) return <Empty title="Hypothesis unavailable" />;
  if (compare !== undefined && (!list.data.some(row => row.id === compare) || compare === selected)) {
    return <Empty title="Comparison unavailable"><RefLink to={hypothesisUrl(id, selected)}>Open this hypothesis</RefLink></Empty>;
  }
  return <Review id={id} rows={list.data} selected={selected} compare={compare} />;
}

export function HypothesesPage({ investigation }: { investigation: Investigation }) {
  const id = investigation.id;
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const numberParam = (key: string) => params.has(key) ? Number(params.get(key)) : undefined;
  const creating = params.has("new");
  const selected = creating ? undefined : numberParam("hypothesis");
  const compare = selected ? numberParam("compare") : undefined;
  const editing = creating || (selected !== undefined && params.has("edit"));
  const seed = creating ? numberParam("finding") : undefined;
  return <div className="reading-width hypotheses-page">
    <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
    <header className="page-heading">
      <h1>{editing ? creating ? "New hypothesis" : "Edit hypothesis" : "Hypotheses"}</h1>
      {!editing && <button className="primary" onClick={() => navigate(newHypothesisUrl(id))}>New hypothesis</button>}
    </header>
    <AnalysisTabs id={id} view="hypotheses" />
    {(editing || selected !== undefined) && <p className="metadata"><RefLink to={hypothesisUrl(id)}>All hypotheses</RefLink></p>}
    {investigation.question && <p className="section-lead preserve">{investigation.question}</p>}
    {editing ? <HypothesisEditor key={`${id}-${selected}-${seed}`} id={id} selected={selected} compare={compare} seed={seed} /> :
      <Browse id={id} selected={selected} compare={compare} />}
  </div>;
}
