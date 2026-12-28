import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { submit } from "./data";
import { loadOriginals, originalsKey, originalsPath, originalUrl, type Original } from "./evidenceData";
import { reportsKey, type FindingCitation } from "./reportData";

export function ArchiveReportSharing({ id, citations }: { id: number; citations: FindingCitation[] }) {
  const client = useQueryClient();
  const key = originalsKey(id);
  const originals = useQuery({ queryKey: key, queryFn: ({ signal }) => loadOriginals(id, signal),
    refetchOnMount: "always", refetchOnWindowFocus: "always" });
  const grant = useMutation({
    mutationFn: (original: number) => submit<Original>(`${originalsPath(id)}/${original}`, "PATCH", { report_allowed: true }),
    onSuccess: updated => {
      client.setQueryData([...key, updated.id], updated);
      client.setQueryData<Original[]>(key, files => files?.map(file => file.id === updated.id ? updated : file));
      void client.invalidateQueries({ queryKey: key, exact: true });
      void client.invalidateQueries({ queryKey: reportsKey(id) });
    },
  });
  if (originals.isError) return <Failure error={originals.error} retry={() => void originals.refetch()} />;
  if (!originals.data) return <p role="status">Checking report access…</p>;
  const required = new Map(citations.map(c => [c.original_id, c.anchor_id]));
  const closed = originals.data.filter(file => required.has(file.id) && !file.report_allowed);
  if (!closed.length) return null;
  const title = closed.every(file => file.kind === "wacz") ? "Archive report sharing" : "Original file sharing";
  return <section className="repeat-notice" aria-label={title}>
    <h3>{title}</h3>
    <p>To preview or create this report, allow citations from each listed file. This permission applies to shared reports that cite the original.</p>
    <ul>{closed.map(file => <li key={file.id}>
      <RefLink newTab to={originalUrl(id, file.id, required.get(file.id))}>{file.filename} · v{file.version} · #{file.id}</RefLink>{" "}
      <button type="button" className="secondary" disabled={grant.isPending}
        aria-label={`Allow report citations from ${file.filename}, version ${file.version}, original ${file.id}`}
        onClick={() => grant.mutate(file.id)}>Allow report citations</button>
    </li>)}</ul>
    {grant.isError && <Failure error={grant.error} />}
  </section>;
}
