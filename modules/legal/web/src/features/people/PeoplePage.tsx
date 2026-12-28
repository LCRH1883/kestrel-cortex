import { PlusOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import { useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { useActiveCode } from "@caseorg/ui/AppHeader";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { AddPersonModal } from "./AddPersonModal";
import { peopleAcrossApi, personOf, type PeopleFilter } from "./api";
import { PeopleTable } from "./PeopleTable";
import { peopleTab } from "./peopleTabWords";
import { PeopleTabs } from "./PeopleTabs";
import { usePersonTabs } from "./PersonProfile";
import "./people-page.css";

const NOT_LISTED = "This record is not a person of this case, or it was merged into another record.";
const INTRO = "Parties, lawyers, witnesses and other people in this case, with their role, contact details and links.";

/**
 * People in the active case: everyone who is a party to a claim or has a case role in this proceeding. The People & things
 * tabs (?tab=parties|witnesses), one filter bar and the list; the open person (?person=) shows in the details panel.
 */
export function PeoplePage() {
  const { code: routeCode } = useParams();
  const activeCode = useActiveCode();
  const caseCode = routeCode ?? activeCode ?? "";
  const [params, setParams] = useSearchParams();
  const [addOpen, setAddOpen] = useState(false);
  const personId = Number(params.get("person")) || undefined;
  const filter: PeopleFilter = {
    q: params.get("q") ?? "",
    case: caseCode || (params.get("case") ?? ""),
    role: params.get("role") ?? "",
    side: params.get("side") ?? "",
    kind: params.get("kind") ?? "",
  };
  const filtered = Boolean(filter.q || filter.role || filter.side || filter.kind || (!caseCode && filter.case));
  const set = (change: Record<string, string | undefined>, replace = false) =>
    setParams(
      () => {
        // Build on the address as it is now: a delayed search update must not bring back filters cleared since.
        const next = new URLSearchParams(window.location.search);
        for (const [k, v] of Object.entries(change)) {
          if (k === "case" && caseCode) {
            next.delete(k);
            continue;
          }
          if (v) next.set(k, v);
          else next.delete(k);
        }
        return next;
      },
      { replace },
    );

  // Everyone in this case (for filter choices and to show the selected person whatever the filters are)…
  const baseFilter: Partial<PeopleFilter> = caseCode ? { case: caseCode } : {};
  const everyone = useQuery({
    queryKey: ["people-across", baseFilter],
    queryFn: () => peopleAcrossApi.list(baseFilter),
  });
  // …and the list as filtered by the server.
  const list = useQuery({
    queryKey: ["people-across", filter],
    queryFn: () => peopleAcrossApi.list(filter),
    enabled: filtered,
    placeholderData: (prev) => prev,
  });
  const shown = filtered ? list : everyone;
  const person = personOf(everyone.data, personId);
  const tab = peopleTab(params.get("tab"));
  const panel = usePersonTabs(person, caseCode || undefined);
  const count = everyone.data?.people.length;

  return (
    <Workspace id="people" limits={{ right: { def: 348, min: 300, max: 560 } }} reveal={{ right: person?.party_id }}
      right={panel ?? {
        title: "Details", label: "Names, identifiers, addresses and links",
        content: <p className="panel-hint">{personId && everyone.isSuccess ? NOT_LISTED : "Choose someone to see their role, contact details and links."}</p>,
      }}>
      <PageHeader title={caseCode ? "People & things" : "People"}
        sub={count !== undefined && `${count} ${count === 1 ? "person or organization" : "people and organizations"}${caseCode ? " in this case" : ""}`}
        actions={<Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setAddOpen(true)}>Add person</Button>} />
      <PageTabs><PeopleTabs active={tab} onSelect={(t) => set({ tab: t === "everyone" ? "" : t }, true)} /></PageTabs>
      <PeopleTable caseCode={caseCode || undefined} tab={tab} data={shown.data} options={everyone.data} loading={shown.isPending}
        error={shown.isError || everyone.isError} filter={filter} selectedId={person?.party_id}
        onFilter={(change) => set(change, true)} onSelect={(id) => set({ person: String(id) })}
        onAdd={() => setAddOpen(true)} intro={INTRO} />
      <AddPersonModal open={addOpen} defaultCaseCode={caseCode || filter.case || undefined} lockCase={Boolean(caseCode)}
        onClose={() => setAddOpen(false)} onCreated={(id) => set({ person: String(id) })} />
    </Workspace>
  );
}
