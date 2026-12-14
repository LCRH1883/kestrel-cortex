import { PlusOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button } from "antd";
import { useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { useActiveCode } from "@caseorg/ui/AppHeader";
import { PersonDetails } from "@caseorg/ui/people/PersonDetails";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { AddPersonModal } from "./AddPersonModal";
import { peopleAcrossApi, type PeopleFilter } from "./api";
import { PeopleList } from "./PeopleList";
import { PersonCentre } from "./PersonCentre";
import "./people-page.css";

const NOT_LISTED =
  "This record is not a person of this case, or it was merged into another record. Its details are on the right.";
const INTRO =
  "Parties, lawyers, witnesses and other people in this case. Choose someone to see their role and where they " +
  "appear in this case's chats.";

/**
 * People in the active case: everyone who is a party to a claim or has a case role in this proceeding.
 * Left: search, filters and the list · centre: the person's role and chat appearances in this case ·
 * right: their contact details, addresses, links and merging.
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
      (prev) => {
        const next = new URLSearchParams(prev);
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
  const person = everyone.data?.people.find((p) => p.party_id === personId);

  return (
    <Workspace
      id="people"
      limits={{ left: { def: 300, min: 220, max: 440 }, right: { def: 380, min: 300, max: 560 } }}
      reveal={{ right: person?.party_id }}
      left={{
        title: "People",
        label: caseCode ? "People in this case" : "People",
        extra: (
          <Button
            type="primary"
            size="small"
            icon={<PlusOutlined />}
            onClick={() => setAddOpen(true)}
          >
            Add person
          </Button>
        ),
        content: (
          <PeopleList
            caseCode={caseCode || undefined}
            data={shown.data}
            options={everyone.data}
            loading={shown.isPending}
            filter={filter}
            onFilter={(change) => set(change, true)}
            selectedId={person?.party_id}
            onSelect={(id) => set({ person: String(id) })}
          />
        ),
      }}
      right={{
        title: person?.kind === "organization" ? "Organization" : "Person",
        label: "Names, identifiers, addresses and links",
        content: person ? (
          <div className="pw-detail">
            <PersonDetails
              key={`${caseCode}:${person.party_id}`}
              partyId={person.party_id}
              caseCode={caseCode || undefined}
              name={person.name}
            />
          </div>
        ) : (
          <p className="pw-detail pw-empty">Choose someone to see their names, numbers, addresses and links.</p>
        ),
      }}
    >
      <div className="pw-centre">
        {shown.isError || everyone.isError ? (
          <div className="pw-body">
            <Alert type="error" showIcon message="Could not load the people." />
          </div>
        ) : person ? (
          <PersonCentre key={`${caseCode}:${person.party_id}`} person={person} caseCode={caseCode || undefined} />
        ) : (
          <div className="pw-body">
            <h1 className="pw-title">People</h1>
            <p className="pw-sub">
              {personId && !everyone.isPending ? NOT_LISTED : INTRO}
            </p>
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={() => setAddOpen(true)}
              style={{ marginTop: 12 }}
            >
              Add person or organization
            </Button>
          </div>
        )}
      </div>
      <AddPersonModal
        open={addOpen}
        defaultCaseCode={caseCode || filter.case || undefined}
        lockCase={Boolean(caseCode)}
        onClose={() => setAddOpen(false)}
        onCreated={(id) => set({ person: String(id) })}
      />
    </Workspace>
  );
}
