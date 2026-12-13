import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Result, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { Navigate, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { linkedCasesApi, linkedCasesKey } from "@caseorg/api-client/linkedCases";
import { groupsApi, groupsQueryKey } from "@caseorg/ui/parties/api";
import { proceedingName } from "@caseorg/ui/cases/proceedingName";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { AllCases } from "./AllCases";
import { caseTrashKey, DeletedCases } from "./CaseTrash";
import { CourtDetails } from "./CourtDetails";
import { CaseNotes } from "./CaseNotes";
import { CaseOverview } from "./CaseOverview";
import { refreshCase } from "./refresh";
import { GroupDetail } from "./groups/GroupDetail";
import { LinkedCasesSection } from "./links/LinkedCasesSection";
import { GroupsSection } from "./groups/GroupsSection";
import { reliefApi, reliefKey } from "./relief/api";
import { ReliefDetail } from "./relief/ReliefDetail";
import { ReliefSection } from "./relief/ReliefSection";
import { AddPartyModal, type FixedParty } from "./parties/AddPartyModal";
import { partiesApi } from "./parties/api";
import { PartiesSection } from "./parties/PartiesSection";
import { PartyDetail } from "./parties/PartyDetail";
import { caseRolesApi } from "./people/api";
import { CaseRoleDetail } from "./people/CaseRoleDetail";
import { CaseRolesSection } from "./people/CaseRolesSection";
import "./case.css";

const SECTIONS = [
  { key: "all", label: "All cases" },
  { key: "overview", label: "Overview" },
  { key: "parties", label: "Parties" },
  { key: "groups", label: "Groups" },
  { key: "relief", label: "Relief sought" },
  { key: "lawyers", label: "Lawyers" },
  { key: "people", label: "Other people" },
  { key: "details", label: "Court details" },
  { key: "notes", label: "Case notes" },
  { key: "linked", label: "Linked cases" },
  { key: "trash", label: "Deleted cases" },
] as const;
type SectionKey = (typeof SECTIONS)[number]["key"];

/**
 * The Case page: everything about one case in one place.
 * Left: sections · centre: the chosen section · right: the selected party, lawyer or person.
 * "All cases" (/c/:code/case/all) lists every case above this case's own sections, and starts new ones.
 * "Deleted cases" (/c/:code/case/trash) lists cases in the Trash, to restore or erase.
 * URL: /c/:code/case[/:section][?party=<id>|?entry=<case role id>]. An earlier code (before a rename)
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
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const partyId = Number(params.get("party")) || undefined;
  const parties = useQuery({
    queryKey: ["case-parties", code],
    queryFn: () => partiesApi.list(code),
    enabled: ["parties", "groups", "lawyers", "people"].includes(section) && proceeding.data?.code === code,
  });
  const groups = useQuery({
    queryKey: groupsQueryKey(code),
    queryFn: () => groupsApi.list(code),
    enabled: proceeding.data?.code === code,
  });
  // Role groups follow the parties, so reload groups whenever the party list reloads.
  const refetchGroups = groups.refetch;
  useEffect(() => {
    if (parties.dataUpdatedAt) void refetchGroups();
  }, [parties.dataUpdatedAt, refetchGroups]);
  const relief = useQuery({
    queryKey: [...reliefKey(code), "all"],
    queryFn: () => reliefApi.list(code),
    enabled: proceeding.data?.code === code,
  });
  const reliefId = params.get("relief") ?? undefined;
  const selectedRelief = section === "relief" ? relief.data?.find((r) => r.local_id === reliefId) : undefined;
  const selectRelief = (id: string | undefined) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (id) next.set("relief", id);
      else next.delete("relief");
      return next;
    });
  const groupId = Number(params.get("group")) || undefined;
  const selectedGroup = section === "groups" ? groups.data?.find((g) => g.id === groupId) : undefined;
  const selectGroup = (id: number | undefined) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (id) next.set("group", String(id));
      else next.delete("group");
      return next;
    });
  const selected = section === "parties" ? parties.data?.find((x) => x.id === partyId) : undefined;
  const isRoles = section === "lawyers" || section === "people";
  const roleFilter = section === "lawyers" ? { role: "lawyer" } : { exclude: "lawyer" };
  const roles = useQuery({
    queryKey: ["case-roles", code, section],
    queryFn: () => caseRolesApi.list(code, roleFilter),
    enabled: isRoles && proceeding.data?.code === code,
  });
  // Counts for the section list: everyone acting now, split into lawyers and other people.
  const allRoles = useQuery({
    queryKey: ["case-roles", code, "all"],
    queryFn: () => caseRolesApi.list(code, {}),
    enabled: proceeding.data?.code === code,
  });
  const actingNow = (allRoles.data ?? []).filter((r) => r.is_current);
  const deleted = useQuery({ queryKey: caseTrashKey, queryFn: () => api<unknown[]>("case-trash") });
  const linked = useQuery({ queryKey: linkedCasesKey(code), queryFn: () => linkedCasesApi.list(code), enabled: !!code });
  const counts: Partial<Record<SectionKey, number>> = {
    parties: proceeding.data?.parties.length,
    groups: groups.data?.length,
    relief: relief.data?.length,
    lawyers: actingNow.filter((r) => r.role === "lawyer").length,
    people: actingNow.filter((r) => r.role !== "lawyer").length,
    linked: linked.data?.length,
    trash: deleted.data?.length,
  };
  const entryId = Number(params.get("entry")) || undefined;
  const selectedRole = isRoles ? roles.data?.find((r) => r.id === entryId) : undefined;
  const selectEntry = (id: number | undefined) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (id) next.set("entry", String(id));
      else next.delete("entry");
      return next;
    });
  const [adding, setAdding] = useState<{ role?: string; fixed?: FixedParty } | null>(null);
  const selectParty = (id: number | undefined) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (id) next.set("party", String(id));
      else next.delete("party");
      return next;
    });

  // The server answers an old code with the case's current code.
  useEffect(() => {
    if (proceeding.data && proceeding.data.code !== code) {
      navigate(`/c/${proceeding.data.code}/case${sectionParam ? `/${sectionParam}` : ""}`, { replace: true });
    }
  }, [proceeding.data, code, sectionParam, navigate]);

  if (!SECTIONS.some((s) => s.key === section)) return <Navigate to={`/c/${code}/case`} replace />;
  if (proceeding.isError) {
    return <Result status="404" title="Case not found" subTitle={`There is no case with code ${code}.`} />;
  }
  const p = proceeding.data;
  const current = section as SectionKey;
  const go = (key: SectionKey) => navigate(key === "overview" ? `/c/${code}/case` : `/c/${code}/case/${key}`);

  return (
    <Workspace
      id="case-page"
      limits={{ left: { def: 220, min: 180, max: 320 }, right: { def: 380, min: 300, max: 560 } }}
      reveal={{ right: selected?.id ?? selectedRole?.id ?? selectedGroup?.id ?? selectedRelief?.id }}
      right={
        isRoles
          ? {
              label: section === "lawyers" ? "Lawyer details" : "Person details",
              title: section === "lawyers" ? "Lawyer" : "Person",
              content: selectedRole ? (
                <CaseRoleDetail
                  key={selectedRole.id}
                  code={code}
                  role={selectedRole}
                  lawyers={section === "lawyers"}
                  parties={parties.data ?? []}
                  onGone={() => selectEntry(undefined)}
                />
              ) : (
                <p className="case-detail case-missing">Choose someone to see and edit their details.</p>
              ),
            }
          : current === "relief"
          ? {
              label: "Relief details",
              title: "Relief",
              content: selectedRelief ? (
                <ReliefDetail
                  key={selectedRelief.id}
                  code={code}
                  item={selectedRelief}
                  all={relief.data ?? []}
                  onGone={() => selectRelief(undefined)}
                />
              ) : (
                <p className="case-detail case-missing">Choose a relief item to see and edit it.</p>
              ),
            }
          : current === "groups"
          ? {
              label: "Group details",
              title: "Group",
              content: selectedGroup ? (
                <GroupDetail
                  key={selectedGroup.id}
                  code={code}
                  group={selectedGroup}
                  groups={groups.data ?? []}
                  parties={parties.data ?? []}
                  onGone={() => selectGroup(undefined)}
                />
              ) : (
                <p className="case-detail case-missing">Choose a group to see and edit it.</p>
              ),
            }
          : current === "parties"
          ? {
              label: "Party details",
              title: selected ? "Party" : "Party details",
              content: selected ? (
                <PartyDetail
                  key={selected.id}
                  code={code}
                  party={selected}
                  parties={parties.data ?? []}
                  onSelect={selectParty}
                  onGone={() => selectParty(undefined)}
                  onAddPerson={(fixed) => setAdding({ fixed })}
                  onAddRole={() =>
                    setAdding({ fixed: { party_id: selected.party_id, name: selected.name, kind: selected.kind } })
                  }
                />
              ) : (
                <p className="case-detail case-missing">Choose a party to see and edit its details.</p>
              ),
            }
          : undefined
      }
      left={{
        label: "Case sections",
        title: p ? proceedingName(p) : "Case",
        content: (
          <>
            <PanelSection title="Cases">
              <ListRow selected={current === "all"} title="All cases" onClick={() => go("all")} />
              <ListRow
                selected={current === "trash"}
                title="Deleted cases"
                trailing={counts.trash ? <span className="num">{counts.trash}</span> : undefined}
                onClick={() => go("trash")}
              />
            </PanelSection>
            <PanelSection title="This case">
              {SECTIONS.filter((s) => s.key !== "all" && s.key !== "trash").map((s) => (
                <ListRow
                  key={s.key}
                  selected={current === s.key}
                  title={s.label}
                  trailing={p && counts[s.key] ? <span className="num">{counts[s.key]}</span> : undefined}
                  onClick={() => go(s.key)}
                />
              ))}
            </PanelSection>
          </>
        ),
      }}
    >
      <div className="case-centre">
        <div className="case-body">
          {current === "all" ? (
            <AllCases current={code} />
          ) : current === "trash" ? (
            <DeletedCases />
          ) : !p ? (
            <Skeleton active />
          ) : current === "overview" ? (
            <CaseOverview proceeding={p} onSection={go} />
          ) : current === "parties" ? (
            <PartiesSection
              parties={parties.data}
              loading={parties.isPending}
              selectedId={partyId}
              onSelect={selectParty}
              onAdd={(role) => setAdding({ role })}
            />
          ) : current === "relief" ? (
            <ReliefSection
              code={code}
              items={relief.data}
              loading={relief.isPending}
              selectedId={reliefId}
              onSelect={selectRelief}
              onAdded={(id) => {
                void queryClient.invalidateQueries({ queryKey: reliefKey(code) });
                selectRelief(id);
              }}
            />
          ) : current === "groups" ? (
            <GroupsSection
              code={code}
              groups={groups.data}
              loading={groups.isPending}
              parties={parties.data ?? []}
              selectedId={groupId}
              onSelect={selectGroup}
              onAdded={(id) => {
                void groups.refetch();
                selectGroup(id);
              }}
            />
          ) : isRoles ? (
            <CaseRolesSection
              key={section}
              code={code}
              lawyers={section === "lawyers"}
              roles={roles.data}
              loading={roles.isPending}
              parties={parties.data ?? []}
              selectedId={entryId}
              onSelect={selectEntry}
              onAdded={(id) => {
                void queryClient.invalidateQueries({ queryKey: ["case-roles", code] });
                void parties.refetch();
                selectEntry(id);
              }}
            />
          ) : current === "notes" ? (
            <CaseNotes key={p.code} proceeding={p} />
          ) : current === "linked" ? (
            <LinkedCasesSection proceeding={p} />
          ) : (
            <CourtDetails proceeding={p} />
          )}
        </div>
      </div>
      <AddPartyModal
        code={code}
        open={adding !== null}
        fixed={adding?.fixed}
        defaultRole={adding?.role}
        onClose={() => setAdding(null)}
        onAdded={(id) => {
          void refreshCase(queryClient, code, "parties");
          selectParty(id);
        }}
      />
    </Workspace>
  );
}
