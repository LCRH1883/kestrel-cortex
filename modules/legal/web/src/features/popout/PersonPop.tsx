import { useQuery } from "@tanstack/react-query";
import { Skeleton } from "antd";
import { PopProblem } from "@caseorg/core-web/features/popout/PopProblem";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { usePopTitle, type PopItem } from "@caseorg/ui/popout/popOut";
import { PanelBody } from "@caseorg/ui/shell/PanelBody";
import { peopleAcrossApi, personOf } from "../people/api";
import "../people/people-page.css";
import { usePersonTabs } from "../people/PersonProfile";
import { personUrl } from "./urls";
import "@caseorg/core-web/features/popout/popContents.css";
import "@caseorg/core-web/features/popout/popPanels.css";

/** A person or organization of the case in a window of its own: the details panel of People, with its tabs. */
export default function PersonPop({ item: { code, id } }: { item: PopItem }) {
  // The People screen's own request: only people of this case are in it.
  const everyone = useQuery({ queryKey: ["people-across", { case: code }], queryFn: () => peopleAcrossApi.list({ case: code }) });
  const person = personOf(everyone.data, id);
  const panel = usePersonTabs(person, code);
  const word = person?.kind === "organization" ? "Organization" : "Person";
  usePopTitle(person && {
    label: <RefLink to={personUrl(code, person.party_id)}>{word}</RefLink>,
    labelText: word,
    title: person.name,
  });
  if (everyone.isPending) return <Skeleton active className="pop-pad" />;
  if (!everyone.data) return <PopProblem missing={`The people of ${code} are not available.`} error={everyone.error} onRetry={() => void everyone.refetch()} />;
  if (!panel) return <PopProblem missing={`This record is not a person of ${code}, or it was merged into another record.`} />;
  return <div className="ws-inspector pop-tabs"><PanelBody spec={{ ...panel, popOut: undefined }} /></div>;
}
