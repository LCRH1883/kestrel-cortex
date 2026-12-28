import { RefLink } from "@caseorg/ui/links/RefLink";
import { binderLookupUrl, readerUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import type { SnapshotData, SourceRef } from "./types";

/** "vol 2 · tab 7 · leaf 143" */
export function paperText(p: SourceRef["paper"][number]): string {
  return `vol ${p.volume} · tab ${p.tab} · leaf ${p.leaf}`;
}

function versionLocation(s: SourceRef): string {
  if (s.locator_label) return `v${s.version} · ${s.locator_label}`;
  if (s.page_start == null) return `v${s.version}`;
  const pages =
    s.page_end != null && s.page_end !== s.page_start ? `pp. ${s.page_start}–${s.page_end}` : `p. ${s.page_start}`;
  return `v${s.version} · ${pages}`;
}

/** The sources and authorities a frozen export cites, with their places in the chosen binder edition. */
export function SnapshotSources({ code, editionId, data }: { code: string; editionId: number | null; data: SnapshotData }) {
  return (
    <>
      <PanelSection title="Source index" count={data.sources.length}>
        {data.sources.length === 0 ? (
          <p className="ex-pad muted">No sources.</p>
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
                        · {versionLocation(s)}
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
