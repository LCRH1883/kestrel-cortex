import { RefLink } from "@caseorg/ui/links/RefLink";
import { binderLookupUrl, claimUrl, propositionUrl, readerUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { analysisHref } from "../selection";
import { when } from "./api";
import type { SnapshotData, SourceRef } from "./types";

/** "vol 2 · tab 7 · leaf 143" */
export function paperText(p: SourceRef["paper"][number]): string {
  return `vol ${p.volume} · tab ${p.tab} · leaf ${p.leaf}`;
}

function pagesText(s: SourceRef): string {
  if (s.page_start == null) return `v${s.version}`;
  const pages =
    s.page_end != null && s.page_end !== s.page_start ? `pp. ${s.page_start}–${s.page_end}` : `p. ${s.page_start}`;
  return `v${s.version} · ${pages}`;
}

const Refs = ({ refs }: { refs: string[] }) =>
  refs.length ? <span className="ex-refs">{refs.join(", ")}</span> : <span className="an-none">—</span>;

/** Read-only preview of the frozen snapshot data, as plain tables. It shows exactly what the files carry. */
export function SnapshotPreview({ code, editionId, data }: { code: string; editionId: number | null; data: SnapshotData }) {
  // Shareable editions carry no explanations; drop the empty column rather than show a row of dashes.
  const explained = !!data.relationship?.register.some((r) => r.explanation);
  return (
    <>
      <PanelSection title="Frozen contents">
        <div className="an-pad">
          <PropertyList labelWidth={112}>
            <Prop label="Scope">{data.scope}</Prop>
            {data.filters.length > 0 && <Prop label="Applied">{data.filters.join("; ")}</Prop>}
            <Prop label="Frozen">{when(data.frozen_at)}</Prop>
            <Prop label="Binder edition">
              {data.binder_edition
                ? `${data.binder_edition.label} (frozen ${when(data.binder_edition.frozen_at)})`
                : "No paper locations"}
            </Prop>
            <Prop label="Inputs hash">
              <span className="ex-hash ex-hash-full">{data.revisions.inputs_sha256}</span>
            </Prop>
          </PropertyList>
          <p className="ex-notice">{data.notice}</p>
          {data.legend.length > 0 && (
            <dl className="ex-legend" aria-label="Key">
              {data.legend.map((l) => (
                <div key={l.key}>
                  <dt>{l.label}</dt>
                  <dd>{l.description}</dd>
                </div>
              ))}
            </dl>
          )}
        </div>
      </PanelSection>

      {data.chronology && (
        <PanelSection title="Chronology" count={data.chronology.rows.length}>
          <div className="ex-table">
            <table aria-label="Chronology rows">
              <thead>
                <tr>
                  <th scope="col">#</th>
                  <th scope="col">Date</th>
                  <th scope="col">Event</th>
                  <th scope="col">Sources</th>
                </tr>
              </thead>
              <tbody>
                {data.chronology.rows.map((r) => (
                  <tr key={r.n}>
                    <td className="num">{r.n}</td>
                    <td className="ex-date">
                      {r.date_label}
                      {r.precision && <div className="cl-meta">{r.precision}</div>}
                    </td>
                    <td>
                      {r.description}
                      {r.dispute && <div className="ex-dispute">{r.dispute}</div>}
                    </td>
                    <td>
                      <Refs refs={r.sources} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </PanelSection>
      )}

      {data.matrix && (
        <PanelSection title="Issue matrix" count={data.matrix.claims.length}>
          {data.matrix.claims.map((c) => (
            <div key={c.local_id} className="ex-group">
              <div className="ex-group-title">
                <RefLink to={claimUrl(code, c.local_id)}>
                  <span className="id">{c.local_id}</span>
                </RefLink>{" "}
                · {c.title}
              </div>
              {c.elements.map((el, i) => (
                <div key={i} className="ex-table">
                  <table aria-label={`${c.local_id} ${el.label}`}>
                    <caption>
                      {el.label}
                      {el.authorities.length > 0 && <> · authorities {el.authorities.join(", ")}</>}
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Proposition</th>
                        <th scope="col">Supporting</th>
                        <th scope="col">Contrary</th>
                        <th scope="col">Qualifying</th>
                        <th scope="col">Positions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {el.propositions.length === 0 ? (
                        <tr>
                          <td colSpan={5} className="an-none">
                            No propositions.
                          </td>
                        </tr>
                      ) : (
                        el.propositions.map((p) => (
                          <tr key={p.local_id}>
                            <td>
                              <RefLink to={propositionUrl(code, p.local_id)}>
                                <span className="id">{p.local_id}</span>
                              </RefLink>{" "}
                              {p.text}
                            </td>
                            <td>
                              <Refs refs={p.supporting} />
                            </td>
                            <td>
                              <Refs refs={p.contrary} />
                            </td>
                            <td>
                              <Refs refs={p.qualifying} />
                            </td>
                            <td>{p.positions.map((x) => `${x.party}: ${x.stance}`).join("; ") || "—"}</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                  {el.gaps.length > 0 && (
                    <ul className="ex-list" aria-label="Gaps">
                      {el.gaps.map((g, j) => (
                        <li key={j}>Gap: {g}</li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </div>
          ))}
        </PanelSection>
      )}

      {data.relationship && (
        <>
          <PanelSection title="Diagrams" count={data.relationship.diagrams.length}>
            {data.relationship.diagrams.map((d) => (
              <div key={d.n} className="ex-group">
                <div className="ex-group-title">
                  Diagram {d.n} · {d.title}
                </div>
                <div className="ex-table">
                  <table aria-label={`Diagram ${d.n} connections`}>
                    <caption>
                      {d.nodes.length} {d.nodes.length === 1 ? "item" : "items"} · {d.edges.length}{" "}
                      {d.edges.length === 1 ? "connection" : "connections"}
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Register</th>
                        <th scope="col">From</th>
                        <th scope="col">Connection</th>
                        <th scope="col">To</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.edges.map((e) => {
                        const label = (id: string) => {
                          const n = d.nodes.find((x) => x.id === id);
                          return n ? `${n.id} ${n.label}` : id;
                        };
                        return (
                          <tr key={e.id}>
                            <td className="ex-ref">{e.register}</td>
                            <td>{label(e.from)}</td>
                            <td>{e.label}</td>
                            <td>{label(e.to)}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            ))}
          </PanelSection>
          <PanelSection title="Register" count={data.relationship.register.length}>
            <div className="ex-table">
              <table aria-label="Register">
                <thead>
                  <tr>
                    <th scope="col">Ref</th>
                    <th scope="col">Connection</th>
                    {explained && <th scope="col">Explanation</th>}
                    <th scope="col">Sources</th>
                  </tr>
                </thead>
                <tbody>
                  {data.relationship.register.map((r) => (
                    <tr key={r.ref}>
                      <td className="ex-ref">{r.ref}</td>
                      <td>
                        {r.from} <span className="ex-rel">{r.relation}</span> {r.to}
                      </td>
                      {explained && <td>{r.explanation || <span className="an-none">—</span>}</td>}
                      <td>
                        <Refs refs={r.sources} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </PanelSection>
        </>
      )}

      {data.proof && (
        <PanelSection title="Reasoning steps" count={data.proof.steps.length}>
          {data.proof.steps.map((st) => (
            <div key={st.local_id} className="ex-group">
              <div className="ex-group-title">
                <RefLink to={analysisHref(code, "proof", { inference: st.local_id })}>
                  <span className="id">{st.local_id}</span>
                </RefLink>{" "}
                · {st.conclusion}
              </div>
              {st.reasoning && <p className="ex-text">{st.reasoning}</p>}
              {st.groups.map((g, i) => (
                <div key={i} className="ex-table">
                  <table aria-label={`${st.local_id} ${g.label}`}>
                    <caption>
                      {g.label} · {g.kind_label}
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Premise</th>
                        <th scope="col">Sources</th>
                      </tr>
                    </thead>
                    <tbody>
                      {g.premises.map((p, j) => (
                        <tr key={j}>
                          <td>{p.label}</td>
                          <td>
                            <Refs refs={p.sources} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))}
              {st.challenges.length > 0 && (
                <ul className="ex-list" aria-label="Challenges">
                  {st.challenges.map((c, j) => (
                    <li key={j}>
                      <strong>{c.kind_label}</strong> by {c.by}: {c.reasoning} <Refs refs={c.sources} />
                    </li>
                  ))}
                </ul>
              )}
              {st.authorities.length > 0 && <p className="cl-meta ex-text">Authorities: {st.authorities.join(", ")}</p>}
              {st.prompts.length > 0 && (
                <ul className="ex-list" aria-label="Review prompts">
                  {st.prompts.map((p, j) => (
                    <li key={j}>Review prompt: {p}</li>
                  ))}
                </ul>
              )}
            </div>
          ))}
          {data.proof.key.length > 0 && (
            <dl className="ex-legend an-pad" aria-label="Terms">
              {data.proof.key.map((k) => (
                <div key={k.term}>
                  <dt>{k.term}</dt>
                  <dd>{k.meaning}</dd>
                </div>
              ))}
            </dl>
          )}
        </PanelSection>
      )}

      {data.key_events && (
        <PanelSection title="Key events" count={data.key_events.rows.length}>
          <div className="ex-table">
            <table aria-label="Key events">
              <thead>
                <tr>
                  <th scope="col">Date</th>
                  <th scope="col">Event</th>
                  <th scope="col">Priority</th>
                </tr>
              </thead>
              <tbody>
                {data.key_events.rows.map((r, i) => (
                  <tr key={i}>
                    <td className="ex-date">{r.date_label}</td>
                    <td>
                      {r.description}
                      {r.explanation && <div className="cl-meta">{r.explanation}</div>}
                      {r.indicators && <div className="cl-meta">{r.indicators}</div>}
                    </td>
                    <td>{r.priority}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </PanelSection>
      )}

      {data.worksheet && (
        <PanelSection title="Arguments" count={data.worksheet.arguments.length}>
          {data.worksheet.arguments.map((a, i) => (
            <div key={i} className="ex-group">
              <div className="ex-group-title">
                {a.title} <span className="cl-meta">· {a.side}</span>
              </div>
              {a.steps.length > 0 && (
                <ol className="ex-list ex-ol">
                  {a.steps.map((s, j) => (
                    <li key={j}>{s}</li>
                  ))}
                </ol>
              )}
              {a.gaps.length > 0 && (
                <ul className="ex-list" aria-label="Gaps">
                  {a.gaps.map((g, j) => (
                    <li key={j}>Gap: {g}</li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </PanelSection>
      )}

      <PanelSection title="Source index" count={data.sources.length}>
        {data.sources.length === 0 ? (
          <p className="an-pad an-none">No sources.</p>
        ) : (
          <div className="ex-table">
            <table aria-label="Source index" className="ex-sources">
              <thead>
                <tr>
                  <th scope="col">Ref</th>
                  <th scope="col">Source</th>
                  <th scope="col">Paper location</th>
                </tr>
              </thead>
              <tbody>
                {data.sources.map((s) => (
                  <tr key={s.ref} data-ref={s.ref} data-evidence={s.evidence_label}>
                    <td className="ex-ref">{s.ref}</td>
                    <td>
                      <div>
                        <RefLink to={readerUrl(code, s.evidence_label, s.version, s.page_start)}>
                          <span className="id">{s.evidence_label}</span>
                        </RefLink>{" "}
                        · {pagesText(s)}
                        {s.case_labels.length > 0 && <span className="cl-meta"> · {s.case_labels.join(", ")}</span>}
                      </div>
                      <div className="cl-meta">{s.title}</div>
                      {s.quote && <blockquote className="ex-quote">{s.quote}</blockquote>}
                    </td>
                    <td className="ex-paper">
                      {s.paper_missing || s.paper.length === 0 ? (
                        <span className="ex-nopaper">No binder placement in this edition</span>
                      ) : (
                        <ul className="ex-plain">
                          {s.paper.map((p, i) => (
                            <li key={i}>
                              <RefLink to={binderLookupUrl(code, paperText(p).replace(/ · /g, " "), editionId)}>
                                {paperText(p)}
                              </RefLink>
                            </li>
                          ))}
                        </ul>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </PanelSection>

      {data.authorities.length > 0 && (
        <PanelSection title="Authorities" count={data.authorities.length}>
          <div className="ex-table">
            <table aria-label="Authorities">
              <thead>
                <tr>
                  <th scope="col">Ref</th>
                  <th scope="col">Citation</th>
                  <th scope="col">Pinpoint</th>
                  <th scope="col">Role</th>
                </tr>
              </thead>
              <tbody>
                {data.authorities.map((a) => (
                  <tr key={a.ref}>
                    <td className="ex-ref">{a.ref}</td>
                    <td>{a.citation}</td>
                    <td>{a.pinpoint || "—"}</td>
                    <td>{a.role}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </PanelSection>
      )}
    </>
  );
}
