import { ErrorIcon } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import type { FileProblem } from "./fileProblemWords";
import { many } from "./restoreWords";

interface Damaged {
  files: Pick<FileProblem, "id" | "label" | "title" | "version" | "where">[];
  total: number;
  hidden: number;
}

/** Rows of the Diagnostics table, only when a restore found evidence files that do not match their fingerprints. */
export function DamagedFiles() {
  const q = useQuery({ queryKey: ["settings", "diagnostics", "damaged"], queryFn: () => api<Damaged>("settings/diagnostics/damaged") });
  if (!q.data?.total) return null;
  const { files, total, hidden } = q.data;
  return (
    <>
      <tr className="set-table-group">
        <th colSpan={4} scope="rowgroup">Damaged evidence files <span className="num">{total}</span></th>
      </tr>
      {files.map((f) => (
        <tr key={f.id}>
          <td className="mono set-nowrap">{f.label}</td>
          <td>
            <span className="set-mark-line"><ErrorIcon className="set-mark-bad" aria-hidden /> Does not match its fingerprint</span>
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
      {hidden > 0 && (
        <tr><td colSpan={4} className="muted">{many(hidden, "file")} not named here: sealed, or in no case.</td></tr>
      )}
    </>
  );
}
