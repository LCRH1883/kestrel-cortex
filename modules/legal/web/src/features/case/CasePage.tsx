import { useQuery } from "@tanstack/react-query";
import { Result, Skeleton } from "antd";
import { useEffect } from "react";
import { Navigate, useNavigate, useParams } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { linkedCasesApi, linkedCasesKey } from "@caseorg/api-client/linkedCases";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { AllCases } from "./AllCases";
import { DeletedCases } from "./CaseTrash";
import { DetailsPage } from "./details/DetailsPage";
import { CaseFacts, CaseHome } from "./home/CaseHome";
import { LinkedCasesSection } from "./links/LinkedCasesSection";
import { PartiesPage } from "./parties/PartiesPage";
import { RolesPage } from "./people/RolesPage";
import "./case.css";

const SECTIONS = ["overview", "details", "parties", "groups", "relief", "lawyers", "people", "linked", "all", "trash"];

/**
 * The Case pages, each its own screen in the sidebar or the case menu:
 * Overview → Home (/c/:code/case) and Linked cases (/case/linked); Court case → Details (/case/details, /case/relief) and
 * Lawyers (/case/lawyers); People & things → Parties & groups (/case/parties, /case/groups) and Witnesses & others
 * (/case/people); All cases (/case/all) and Deleted cases (/case/trash) from the case menu.
 * URL: /c/:code/case[/:section][?party=|?group=|?relief=|?entry=<case role id>]. An earlier code (before a rename)
 * redirects to the current one.
 */
export function CasePage() {
  const { code = "", section: sectionParam } = useParams();
  const section = sectionParam ?? "overview";
  const navigate = useNavigate();
  const proceeding = useQuery({
    queryKey: ["proceeding", code],
    queryFn: () => api<Proceeding>(`proceedings/${encodeURIComponent(code)}`),
    retry: false,
  });
  const p = proceeding.data;

  // The server answers an old code with the case's current code.
  useEffect(() => {
    if (p && p.code !== code) navigate(`/c/${p.code}/case${sectionParam ? `/${sectionParam}` : ""}`, { replace: true });
  }, [p, code, sectionParam, navigate]);

  if (!SECTIONS.includes(section)) return <Navigate to={`/c/${code}/case`} replace />;
  if (proceeding.isError) {
    return <Result status="404" title="Case not found" subTitle={`There is no case with code ${code}.`} />;
  }
  if (section === "all") return <AllCases current={code} />;
  if (section === "trash") return <DeletedCases />;
  if (!p || p.code !== code) return <div className="panel-pad"><Skeleton active /></div>;
  switch (section) {
    case "details":
    case "relief":
      return <DetailsPage proceeding={p} relief={section === "relief"} />;
    case "parties":
    case "groups":
      return <PartiesPage code={code} atGroups={section === "groups"} />;
    case "lawyers":
    case "people":
      return <RolesPage key={section} code={code} lawyers={section === "lawyers"} />;
    case "linked":
      return <LinkedCasesSection proceeding={p} />;
    default:
      return <Home proceeding={p} />;
  }
}

function Home({ proceeding: p }: { proceeding: Proceeding }) {
  const linked = useQuery({ queryKey: linkedCasesKey(p.code), queryFn: () => linkedCasesApi.list(p.code) });
  return (
    <Workspace id="case-page" limits={{ right: { def: 348, min: 300, max: 560 } }}
      right={{ label: "Case details and notes", title: "This case", content: <CaseFacts proceeding={p} linked={linked.data?.length} /> }}>
      <CaseHome proceeding={p} />
    </Workspace>
  );
}
