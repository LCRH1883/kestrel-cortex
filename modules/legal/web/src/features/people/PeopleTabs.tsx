import { useQuery } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import { thingsApi } from "@caseorg/core-web/features/things/api";
import { useActiveCode } from "@caseorg/ui/AppHeader";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { peopleAcrossApi } from "./api";
import { PEOPLE_TABS, peopleTabCounts, type PeopleTab } from "./peopleTabWords";

/**
 * The tab row of People & things: Everyone · Parties · Witnesses · Places & things, each with its count. The first
 * three filter the People screen (?tab=); Places & things opens its own screen. Places & things only exist in a case.
 */
export function PeopleTabs({ active, onSelect }: { active: PeopleTab | "things"; onSelect?: (tab: PeopleTab) => void }) {
  const { code: routeCode } = useParams();
  const activeCode = useActiveCode();
  const code = routeCode ?? activeCode ?? "";
  const navigate = useNavigate();
  const base = code ? { case: code } : {};
  const people = useQuery({ queryKey: ["people-across", base], queryFn: () => peopleAcrossApi.list(base) });
  const things = useQuery({ queryKey: ["things", code], queryFn: () => thingsApi.list(code), enabled: !!code });
  const counts = people.data ? peopleTabCounts(people.data.people, code || undefined) : undefined;
  const tabs = [
    ...PEOPLE_TABS.map((t) => ({ key: t.key, label: t.label, title: t.title, count: counts?.[t.key] })),
    ...(code ? [{ key: "things", label: "Places & things", title: "Places, objects and documents you do not hold",
      count: things.data?.things.length }] : []),
  ];
  return (
    <ViewTabs label="People and things views" tabs={tabs} active={active}
      onSelect={(key) => {
        if (key === "things") navigate(`/c/${code}/things`);
        else if (onSelect) onSelect(key as PeopleTab);
        else navigate(`${code ? `/c/${code}` : ""}/people${key === "everyone" ? "" : `?tab=${key}`}`);
      }} />
  );
}
