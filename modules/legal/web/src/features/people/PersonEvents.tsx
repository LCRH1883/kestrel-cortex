import { useQuery } from "@tanstack/react-query";
import { Alert, Skeleton } from "antd";
import { api } from "@caseorg/api-client/api";
import { PanelLines } from "@caseorg/core-web/features/things/PanelWho";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { timelineUrl, type ChronEvent } from "@caseorg/core-web/features/chronology/types";

export const personEventsKey = (code: string, partyId: number) => ["person-events", code, partyId] as const;

export function usePersonEvents(code: string | undefined, partyId: number) {
  return useQuery({
    queryKey: personEventsKey(code ?? "", partyId),
    queryFn: () => api<{ events: ChronEvent[] }>(timelineUrl(code!, { party: partyId })),
    enabled: !!code,
  });
}

/** The person's events in this case: the chronology filtered to them (a role, or an account they gave). */
export function PersonEvents({ code, partyId, name }: { code: string; partyId: number; name: string }) {
  const found = usePersonEvents(code, partyId);
  if (found.isPending) return <div className="panel-pad"><Skeleton active paragraph={{ rows: 3 }} /></div>;
  if (found.isError) return <Alert type="error" showIcon title="Could not load this person's events." />;
  const events = found.data.events;
  if (events.length === 0) return <p className="panel-hint">No events in this case name {name} yet.</p>;
  return (
    <PanelLines label={`Events that name ${name}`} rows={events.map((e) => {
      const roles = e.roles.filter((r) => r.party.id === partyId).map((r) => r.role_label);
      const accounts = e.accounts.filter((a) => a.party?.id === partyId).length;
      return {
        key: e.id,
        lead: e.date_label,
        main: <RefLink to={chronologyEventUrl(code, e.id)}>{e.description}</RefLink>,
        under: [...roles, accounts ? `Gave ${accounts === 1 ? "an account" : `${accounts} accounts`}` : ""].filter(Boolean).join(" · "),
      };
    })} />
  );
}
