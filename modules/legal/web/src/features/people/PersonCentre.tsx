import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { RefLink } from "@caseorg/ui/links/RefLink";
import type { PersonAcross, RoleInCase } from "./api";
import { PersonAppearances } from "./PersonAppearances";

/** Where a role is edited on the Case page. */
function roleUrl(r: RoleInCase): string {
  const base = `/c/${encodeURIComponent(r.case.code)}/case`;
  if (r.source === "party") return `${base}/parties?party=${r.id}`;
  return `${base}/${r.role === "lawyer" ? "lawyers" : "people"}?entry=${r.id}`;
}

const dash = <span className="muted">—</span>;

/** Centre of the People page: what the person is in this case, then where they appear in its chats. */
export function PersonCentre({ person, caseCode }: { person: PersonAcross; caseCode?: string }) {
  const roles = caseCode ? person.roles.filter((r) => r.case.code === caseCode) : person.roles;
  return (
    <div className="pw-body">
      <h1 className="pw-title">{person.name}
        {caseCode && <RecordLinks code={caseCode} source={`person:${person.party_id}`} links={
          person.roles.filter(r => r.case.code !== caseCode).map(r => ({
            group: "Other cases", title: r.case.label, url: `/c/${r.case.code}/people?person=${person.party_id}`,
          }))
        } />}
      </h1>
      <p className="pw-sub">
        {person.kind === "organization" ? "Organization" : "Person"}
        {person.short_name && ` · short name ${person.short_name}`}
      </p>

      <h2 className="pw-h">{caseCode ? "Role in this case" : "Roles in cases"}</h2>
      <div className="pw-scroll">
        <table className="pw-table">
          <thead>
            <tr>
              {!caseCode && <th scope="col">Case</th>}
              <th scope="col">Role</th>
              <th scope="col">Side</th>
              <th scope="col">Status</th>
              <th scope="col">Connection</th>
              <th scope="col">Acts for</th>
            </tr>
          </thead>
          <tbody>
            {roles.map((r) => (
              <tr key={`${r.source}-${r.id}`}>
                {!caseCode && (
                  <td>
                    <RefLink to={`/c/${encodeURIComponent(r.case.code)}/case`}>{r.case.label}</RefLink>
                  </td>
                )}
                <td>
                  <RefLink to={roleUrl(r)} title="Open on the Case page">
                    {r.role_label}
                  </RefLink>
                  {r.title && <span className="muted"> · {r.title}</span>}
                  {r.firm && <span className="muted"> · {r.firm}</span>}
                </td>
                <td>{r.side && r.side !== "unknown" ? r.side_label : dash}</td>
                <td>
                  {r.status_label}
                  {r.source === "case_role" && !r.is_current && " · no longer current"}
                </td>
                <td>{r.connection_label || (r.source === "party" ? "Party to the claim" : dash)}</td>
                <td>{r.acts_for.length ? r.acts_for.join(", ") : dash}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <PersonAppearances key={`${caseCode ?? ""}:${person.party_id}`} partyId={person.party_id} caseCode={caseCode} />
    </div>
  );
}
