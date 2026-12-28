import { useQuery } from "@tanstack/react-query";
import { Alert } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { byTranscript, testimonyApi, transcriptLineUrl, type TestimonyAbout, type TestimonyLine } from "./testimony";
import "./testimony.css";

export const testimonyKey = (code: string, about: TestimonyAbout) => ["testimony", code, about] as const;

/** The lines for a Testimony tab, shared by the tab's count and its list (one request). */
export function useTestimony(code: string, about: TestimonyAbout, enabled = true) {
  return useQuery({
    queryKey: testimonyKey(code, about), queryFn: () => testimonyApi.mentions(code, about), enabled: enabled && !!code,
  });
}

/** Transcript lines that name someone or something, by transcript; each opens the transcript at its page:line. */
export function TestimonyList({ code, name, lines, isError }: {
  code: string;
  name: string;
  lines: TestimonyLine[] | undefined;
  isError?: boolean;
}) {
  if (isError) return <Alert type="error" showIcon title="Could not load the testimony." />;
  if (!lines) return <p className="ty-empty">Loading…</p>;
  if (lines.length === 0) {
    return (
      <p className="ty-empty">
        No transcript line in this case names {name} by any of their names. Transcripts are added in Evidence ›
        Transcripts.
      </p>
    );
  }
  return (
    <div className="ty-list">
      {byTranscript(lines).map((g) => (
        <section key={g.label}>
          <h3 className="ty-h">
            <span className="ty-label num">{g.label}</span> {g.title}
            {g.witness && <span className="muted"> · witness {g.witness}</span>}
          </h3>
          <table className="ty-grid">
            <thead>
              <tr><th scope="col">Page:line</th><th scope="col">Speaker</th><th scope="col">Line</th></tr>
            </thead>
            <tbody>
              {g.lines.map((l) => (
                <tr key={`${l.page}:${l.line}`}>
                  <td className="num">
                    <RefLink to={transcriptLineUrl(code, l)} title={`Open ${l.label} at ${l.page}:${l.line}`}>
                      {l.page}:{l.line}
                    </RefLink>
                  </td>
                  <td>{l.speaker || <span className="muted">—</span>}</td>
                  <td className="ty-text">
                    {l.text}
                    {l.name.toLocaleLowerCase() !== name.toLocaleLowerCase() && (
                      <span className="muted"> · as “{l.name}”</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
    </div>
  );
}
