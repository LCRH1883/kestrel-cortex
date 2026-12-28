import { useQuery } from "@tanstack/react-query";
import { Button, Popover, Skeleton } from "antd";
import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import "./people.css";
import { peopleApi } from "./api";

export interface HoverPerson {
  id: number;
  name: string;
  kind: string;
  roles: string[];
  side_label: string;
}

/**
 * What a linked name says about the person, on hover or focus: roles and side in this case, contact details
 * (read for this case only, so addresses for other cases stay out), and two ways on.
 */
export function PersonHoverCard({ person, caseCode, filterHref, profileHref, children }: {
  person: HoverPerson;
  caseCode: string;
  /** Where "Add to filter" goes, e.g. the chronology filtered to this person. */
  filterHref: string;
  profileHref: string;
  children: ReactNode;
}) {
  return (
    <Popover
      trigger={["hover", "focus"]}
      mouseEnterDelay={0.3}
      destroyOnHidden
      content={<CardBody person={person} caseCode={caseCode} filterHref={filterHref} profileHref={profileHref} />}
    >
      {children}
    </Popover>
  );
}

function CardBody({ person, caseCode, filterHref, profileHref }: {
  person: HoverPerson; caseCode: string; filterHref: string; profileHref: string;
}) {
  const navigate = useNavigate();
  const detail = useQuery({
    queryKey: ["person", person.id, caseCode],
    queryFn: () => peopleApi.get(person.id, caseCode),
    staleTime: 60_000,
  });
  const contacts = (detail.data?.identifiers ?? []).filter((i) => i.is_contact).slice(0, 3);
  const what = [person.roles.join(", "), person.side_label].filter(Boolean).join(" · ");
  return (
    <div className="person-hover" aria-label={`About ${person.name}`}>
      <b>{person.name}</b>
      <div className="people-item-meta">
        {person.kind === "organization" ? "Organisation" : "Person"}{what ? ` · ${what}` : ""}
      </div>
      {detail.isPending ? <Skeleton active title={false} paragraph={{ rows: 1 }} /> : contacts.length > 0 && (
        <ul className="person-hover-contacts">
          {contacts.map((c) => (
            <li key={c.id}>
              <span className="people-item-meta">{c.kind_label}{c.label ? ` (${c.label})` : ""}:</span> {c.value}
            </li>
          ))}
        </ul>
      )}
      <div className="person-hover-actions">
        <Button size="small" onClick={() => navigate(filterHref)}>Add to filter</Button>
        <Button size="small" onClick={() => navigate(profileHref)}>Open profile</Button>
      </div>
    </div>
  );
}
