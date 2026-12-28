import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "antd";
import { TurnIntoTaskModal } from "@caseorg/core-web/features/tasks/TurnIntoTaskModal";
import { BookOutlined, CheckSquareOutlined, ClockCircleOutlined } from "@caseorg/ui/icons";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { personUrl } from "../popout/urls";
import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { TestimonyList, useTestimony } from "@caseorg/core-web/features/testimony/TestimonyList";
import { NameMark } from "@caseorg/core-web/features/things/ItemTable";
import { PanelWho } from "@caseorg/core-web/features/things/PanelWho";
import { countedTab } from "@caseorg/core-web/features/things/ThingProfile";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PersonDetails } from "@caseorg/ui/people/PersonDetails";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import type { SidePanel } from "@caseorg/ui/shell/Workspace";
import type { PersonAcross, RoleInCase } from "./api";
import { MakeBinder } from "./MakeBinder";
import { PersonAppearances } from "./PersonAppearances";
import { PersonEvents, usePersonEvents } from "./PersonEvents";
import { PersonFiles } from "./PersonFiles";
import { RoleChip } from "./RoleChip";
import { ProfileWait, SpeaksTo } from "./SpeaksTo";
import { usePersonProfile } from "./summaryApi";
import { knownDate, LAST_KIND } from "./summaryWords";
import { WhyTheyMatter } from "./WhyTheyMatter";
import { plural } from "./words";

/** Where a role is edited: Parties & groups, Lawyers, or Witnesses & others. */
function roleUrl(r: RoleInCase): string {
  const base = `/c/${encodeURIComponent(r.case.code)}/case`;
  if (r.source === "party") return `${base}/parties?party=${r.id}`;
  return `${base}/${r.role === "lawyer" ? "lawyers" : "people"}?entry=${r.id}`;
}

/**
 * The details panel of one person, in tabs: Profile (why they matter, what they can speak to, what they are in the case,
 * then their contact details, addresses and links), Events (the chronology filtered to them), Files (their files, what
 * they sent and the chats they come up in) and Testimony (transcript lines that name them). Outside a case there are only
 * the profile and their chats.
 */
export function usePersonTabs(person: PersonAcross | undefined, caseCode?: string): SidePanel | null {
  const [tab, setTab] = useState("details");
  const [task, setTask] = useState(false);
  const [binder, setBinder] = useState(0); // the person it is for: choosing someone else closes it
  const navigate = useNavigate();
  const id = person?.party_id ?? 0;
  const events = usePersonEvents(person && caseCode, id);
  const testimony = useTestimony(caseCode ?? "", { person: id }, !!person && !!caseCode);
  const profile = usePersonProfile(person && caseCode, id);
  if (!person) return null;
  // In whichever tab is open: a panel has no other place for a window of its own.
  const window = caseCode && (
    <>
      <TurnIntoTaskModal code={caseCode} open={task} onClose={() => setTask(false)}
        defaults={{ source_label: person.name, source_url: personUrl(caseCode, id) }} />
      {binder === id && <MakeBinder key={id} code={caseCode} partyId={id} name={person.name} onClose={() => setBinder(0)} />}
    </>
  );
  return {
    title: person.kind === "organization" ? "Organization" : "Person",
    label: "Names, identifiers, addresses and links",
    activeTab: tab,
    onTabChange: setTab,
    menu: caseCode ? [
      { key: "binder", label: "Make a binder…", icon: <BookOutlined />, onSelect: () => setBinder(id) },
      { key: "chronology", label: "Show in chronology", icon: <ClockCircleOutlined />,
        onSelect: () => navigate(`/c/${encodeURIComponent(caseCode)}/chronology?party=${id}`) },
      { key: "task", label: "New task", icon: <CheckSquareOutlined />, onSelect: () => setTask(true) },
    ] : undefined,
    popOut: caseCode ? { kind: "person", code: caseCode, id: String(id) } : undefined,
    tabs: [
      { key: "details", label: "Profile", children: <Profile key={id} person={person} caseCode={caseCode} openFiles={() => setTab("files")} /> },
      ...(caseCode ? [{
        key: "events", name: "Events", label: countedTab("Events", events.data?.events.length),
        children: <PersonEvents code={caseCode} partyId={id} name={person.name} />,
      }] : []),
      caseCode ? {
        key: "files", name: "Files", label: countedTab("Files", profile.data?.files), destroyOnHidden: true,
        children: <PersonFiles key={`${caseCode}:${id}`} code={caseCode} partyId={id} name={person.name} />,
      } : {
        key: "files", label: "Chats", destroyOnHidden: true, children: <PersonAppearances key={id} partyId={id} />,
      },
      ...(caseCode ? [{
        key: "testimony", name: "Testimony", label: countedTab("Testimony", testimony.data?.length),
        children: (
          <div className="panel-pad">
            <TestimonyList code={caseCode} name={person.name} lines={testimony.data} isError={testimony.isError} />
          </div>
        ),
      }] : []),
    ].map((t) => (t.key === tab ? { ...t, children: <>{t.children}{window}</> } : t)),
  };
}

/** What the case's records hold about them, in numbers that open what they count. */
function InThisCase({ code, id, openFiles }: { code: string; id: number; openFiles: () => void }) {
  const found = usePersonProfile(code, id);
  const d = found.data;
  if (!d) return <PanelSection title="In this case"><ProfileWait found={found} /></PanelSection>;
  const opens = (words: string) => <Button type="link" size="small" className="pw-textlink ref-link" onClick={openFiles}>{words}</Button>;
  const sent = [d.emails && plural(d.emails, "email"), d.letters && plural(d.letters, "letter"),
    d.chat_messages && `${d.chat_messages.toLocaleString("en-CA")} in chats`].filter(Boolean).join(", ");
  const { files, chats } = d.to_review;
  return (
    <PanelSection title="In this case">
      <PropertyList>
        <Prop label="Files">{d.files ? opens(plural(d.files, "file")) : <span className="muted">None yet</span>}</Prop>
        <Prop label="Messages sent">
          {sent ? opens(sent) : <span className="muted">None</span>}
          {d.received > 0 && <span className="muted"> · received {d.received.toLocaleString("en-CA")}</span>}
        </Prop>
        {(files || chats > 0) && (
          <Prop label="To review">
            {files && <RefLink to={files.url}>{plural(files.count, "possible name")} in files</RefLink>}
            {files && chats > 0 && ", "}
            {chats > 0 && opens(`${plural(chats, "possible name")} in chats`)}
          </Prop>
        )}
        <Prop label="Last mentioned">
          {d.last ? <>{knownDate(d.last.date, formatDate)} · <RefLink to={d.last.url}>{LAST_KIND[d.last.kind] ?? d.last.kind}</RefLink></>
            : <span className="muted">No date yet</span>}
        </Prop>
      </PropertyList>
    </PanelSection>
  );
}

function Profile({ person, caseCode, openFiles }: { person: PersonAcross; caseCode?: string; openFiles: () => void }) {
  const roles = caseCode ? person.roles.filter((r) => r.case.code === caseCode) : person.roles;
  return (
    <>
      <PanelWho mark={<NameMark name={person.name} square={person.kind === "organization"} />}
        name={<>{person.name}{caseCode && (
          <RecordLinks code={caseCode} source={`person:${person.party_id}`} links={
            person.roles.filter((r) => r.case.code !== caseCode).map((r) => ({
              group: "Other cases", title: r.case.label, url: `/c/${r.case.code}/people?person=${person.party_id}`,
            }))
          } />
        )}</>}
        sub={`${person.kind === "organization" ? "Organization" : "Person"}${person.short_name ? ` · short name ${person.short_name}` : ""}`} />
      {caseCode && (
        <>
          <WhyTheyMatter code={caseCode} partyId={person.party_id} />
          <SpeaksTo code={caseCode} partyId={person.party_id} name={person.name} organization={person.kind === "organization"} />
          <InThisCase code={caseCode} id={person.party_id} openFiles={openFiles} />
        </>
      )}
      <PanelSection title={caseCode ? "Role in this case" : "Roles in cases"}>
        {roles.map((r) => (
          <div key={`${r.source}-${r.id}`} className="pp-role">
            <PropertyList>
              {!caseCode && <Prop label="Case"><RefLink to={`/c/${encodeURIComponent(r.case.code)}/case`}>{r.case.label}</RefLink></Prop>}
              <Prop label="Role">
                <RefLink to={roleUrl(r)} title="Edit this role">{r.role_label}</RefLink>
                {[r.title, r.firm].filter(Boolean).map((x) => <span key={x} className="muted"> · {x}</span>)}
              </Prop>
              <Prop label="Side">{r.side && r.side !== "unknown" ? r.side_label : undefined}</Prop>
              <Prop label="Status">{r.status_label}{r.source === "case_role" && !r.is_current && " · no longer current"}</Prop>
              <Prop label="Connection">{r.connection_label || (r.source === "party" ? "Party to the claim" : undefined)}</Prop>
              {(r.role === "lawyer" || r.acts_for.length > 0) && <Prop label="Acts for">{r.acts_for.join(", ") || undefined}</Prop>}
            </PropertyList>
          </div>
        ))}
      </PanelSection>
      <PersonDetails key={`${caseCode}:${person.party_id}`} partyId={person.party_id} caseCode={caseCode} name={person.name} />
    </>
  );
}

/** The role chips of one row: each role once. */
export function RoleChips({ roles }: { roles: RoleInCase[] }) {
  const seen = new Set<string>();
  return (
    <span className="it-chips">
      {roles.filter((r) => !seen.has(r.role_label) && seen.add(r.role_label)).map((r) => (
        <RoleChip key={r.role_label} role={r.source === "party" && r.role !== "witness" ? "party" : r.role} label={r.role_label} side={r.side} />
      ))}
    </span>
  );
}
