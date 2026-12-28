import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { DocumentHistory } from "./DocumentHistory";
import { FoundHeader } from "./FoundHeader";

/** Statement runs and name scans of this case, for opening their rows. `scansOnly` is the Names and dates tab. */
export function RecentRuns({ code, scansOnly }: { code: string; scansOnly?: boolean }) {
  const navigate = useNavigate();
  const base = `/c/${encodeURIComponent(code)}`;
  const page = `${base}/analysis/documents`;
  const evidence = <RefLink to={`${base}/evidence`}>Open evidence</RefLink>;
  return <Workspace id="document-runs">
    <FoundHeader code={code} tab={scansOnly ? "names" : "runs"} />
    <div className="an-body di-runs" id="found-content">
      {!scansOnly && <DocumentHistory code={code} operation="statements" title="Statements" onOpen={(id) => navigate(`${page}?job=${id}`)}
        empty={<>No statements read yet. Select PDF, CSV or Excel statements in Evidence, choose AI and then Read statements. {evidence}</>} />}
      <DocumentHistory code={code} operation="mentions" title={scansOnly ? "Recent scans" : "Names and dates"}
        onOpen={(id) => navigate(`${page}?view=names&job=${id}`)}
        empty={<>No name and date scans yet. Select PDF, Word, HTML, Markdown or email documents in Evidence and choose Find
          names and dates. {evidence}</>} />
    </div>
  </Workspace>;
}
