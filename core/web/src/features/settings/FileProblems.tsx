import { WarningFilled } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Skeleton } from "antd";
import { useState, type ReactNode } from "react";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { hiddenWords, problemWords, totalWords, type FileProblemList } from "./fileProblemWords";

const FIRST = 20;

/** Rows of the Diagnostics table: files that could not be read, or only in part, and where each one is used. */
export function FileProblems() {
  const [all, setAll] = useState(false);
  const q = useQuery({
    queryKey: ["settings", "diagnostics", "files"],
    queryFn: () => api<FileProblemList>("settings/diagnostics/files"),
  });
  const note = (text: ReactNode, key?: string) => <tr key={key}><td colSpan={4} className="muted">{text}</td></tr>;
  const heading = (
    <tr className="set-table-group">
      <th colSpan={4} scope="rowgroup">Files with a problem {q.data && <span className="num">{q.data.total}</span>}</th>
    </tr>
  );
  if (q.isPending) return <>{heading}{note(<Skeleton active title={false} paragraph={{ rows: 1 }} />)}</>;
  if (q.isError) return <>{heading}{note(<span role="alert">{q.error.message}</span>)}</>;
  const { files, total, hidden } = q.data;
  const notes = [totalWords(files.length + hidden, total), hiddenWords(hidden)].filter((n): n is string => !!n);
  return (
    <>
      {heading}
      {total === 0 && note("Every file that was processed could be read.")}
      {(all ? files : files.slice(0, FIRST)).map((f) => (
        <tr key={f.id}>
          <td className="mono set-nowrap">{f.label}</td>
          <td>
            <span className="set-mark-line"><WarningFilled className="set-mark-warn" aria-hidden /> {problemWords(f)}</span>
            <span className="settings-note">{f.title}{f.version > 1 ? ` (version ${f.version})` : ""}</span>
          </td>
          <td colSpan={2}>
            <ul className="set-plain">
              {f.where.map((place) => (
                <li key={`${place.name} ${place.url ?? ""}`}>
                  {place.url ? <RefLink to={place.url}>{place.name}</RefLink> : place.name}
                </li>
              ))}
            </ul>
          </td>
        </tr>
      ))}
      {!all && files.length > FIRST &&
        note(<button type="button" className="link-button" onClick={() => setAll(true)}>Show all {files.length} files</button>)}
      {notes.map((text) => note(text, text))}
    </>
  );
}
