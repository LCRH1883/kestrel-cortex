import { useQuery } from "@tanstack/react-query";
import { Alert } from "antd";
import { useState, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import type { SidePanel } from "@caseorg/ui/shell/Workspace";
import { TestimonyList, useTestimony } from "../testimony/TestimonyList";
import { thingsApi, type Thing, type ThingProfile } from "./api";
import { IconMark } from "./ItemTable";
import { KindIcon } from "./KindIcon";
import { PanelLines, PanelWho } from "./PanelWho";
import { ThingDetails } from "./ThingDetails";

/** A panel tab's name with its count. */
export function countedTab(label: string, count?: number): ReactNode {
  return <>{label}{count !== undefined && <> <span className="panel-tab-count num">{count}</span></>}</>;
}

/** The details panel of one place or thing: its details, its events, the files that name it, and testimony. */
export function useThingTabs({ code, thing, others, onGone }: {
  code: string;
  thing: Thing | undefined;
  others: Thing[];
  onGone: () => void;
}): SidePanel | null {
  const [tab, setTab] = useState("details");
  const profile = useQuery({
    queryKey: ["things", code, "profile", thing?.id],
    queryFn: () => thingsApi.profile(code, thing!.id),
    enabled: !!thing,
  });
  const testimony = useTestimony(code, { thing: thing?.id ?? 0 }, !!thing);
  if (!thing) return null;
  const data = profile.data;
  const body = (draw: (data: ThingProfile) => ReactNode) => (
    <>
      {profile.isError && <Alert type="error" showIcon title="Could not load this place or thing." />}
      {profile.isPending && <p className="panel-hint">Loading…</p>}
      {data && draw(data)}
    </>
  );
  return {
    title: "Details",
    label: "Kind, names, address and notes",
    activeTab: tab,
    onTabChange: setTab,
    tabs: [
      {
        key: "details", label: "Details", children: (
          <>
            <PanelWho mark={<IconMark><KindIcon kind={thing.kind} /></IconMark>} name={thing.name}
              sub={[thing.kind_label, thing.address].filter(Boolean).join(" · ")} />
            <ThingDetails key={thing.id} code={code} thing={thing} others={others} onGone={onGone} />
          </>
        ),
      },
      { key: "events", name: "Events", label: countedTab("Events", data?.events.length), children: body((d) => <EventsTab code={code} data={d} />) },
      { key: "documents", name: "Documents", label: countedTab("Documents", data?.documents.length), children: body((d) => <DocumentsTab data={d} />) },
      {
        key: "testimony", name: "Testimony", label: countedTab("Testimony", testimony.data?.length), children: (
          <div className="panel-pad">
            <TestimonyList code={code} name={thing.name} lines={testimony.data} isError={testimony.isError} />
          </div>
        ),
      },
    ],
  };
}

function EventsTab({ code, data }: { code: string; data: ThingProfile }) {
  if (data.events.length === 0) {
    return <p className="panel-hint">No events yet. Open an event in the chronology and add this place or thing to it.</p>;
  }
  return (
    <PanelLines label="Events" rows={data.events.map((e) => ({
      key: e.id,
      lead: e.date_label,
      main: <RefLink to={chronologyEventUrl(code, e.id)}>{e.description}</RefLink>,
      under: <>
        {e.involvement.map((i, n) => (
          <span key={i.id} title={i.note || undefined}>{n > 0 && ", "}{i.involvement_label}</span>
        ))}
        {e.source && ` · ${e.source.label} ${e.source.where}`}
      </>,
    }))} />
  );
}

function DocumentsTab({ data }: { data: ThingProfile }) {
  if (data.documents.length === 0) {
    return <p className="panel-hint">No file in this case names it yet, by any of its names.</p>;
  }
  return (
    <PanelLines label="Files that name it" rows={data.documents.map((d) => ({
      key: d.label,
      lead: d.url ? <RefLink to={d.url}>{d.label}</RefLink> : d.label,
      main: d.title,
      under: <>
        {d.excerpt && <span className="th-excerpt">{d.excerpt}</span>}
        {d.mentions > 0 && <span>Named in {d.mentions} passage{d.mentions === 1 ? "" : "s"} ({d.names.join(", ")}). </span>}
        {d.event_sources > 0 && <span>Source of {d.event_sources} linked event{d.event_sources === 1 ? "" : "s"}.</span>}
      </>,
    }))} />
  );
}
