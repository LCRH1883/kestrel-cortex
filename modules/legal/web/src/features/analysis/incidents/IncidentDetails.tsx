import { DeleteOutlined } from "@caseorg/ui/icons";
import type { UseQueryResult } from "@tanstack/react-query";
import { Alert, Button, Popconfirm, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { ApiError, type Proceeding } from "@caseorg/api-client/api";
import { EventDetail } from "@caseorg/core-web/features/chronology/EventDetail";
import { AddAccountForm } from "@caseorg/core-web/features/chronology/EventForms";
import type { ChronEvent, PartyChoice, SourceRef } from "@caseorg/core-web/features/chronology/types";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import type { IncidentDetail, MemberRow } from "./api";

interface Props {
  code: string;
  inc?: IncidentDetail;
  span: string | null;
  members: MemberRow[];
  /** The selected event, when one is. */
  event?: UseQueryResult<ChronEvent>;
  parties: PartyChoice[];
  others: Proceeding[];
  multiCase: boolean;
  deleting: boolean;
  onDelete: () => void;
  onOpenSource: (s: SourceRef, inCase?: string) => void;
  onShare: (id: number, to: string) => void;
  onSelectEvent: (id: number | undefined) => void;
  onChanged: () => void;
}

/** Right panel "Details": the selected event with its accounts, else the incident itself. */
export function IncidentDetails({ event, ...p }: Props) {
  if (event) return <div className="inc-details"><SelectedEvent {...p} event={event} /></div>;
  const { inc } = p;
  if (!inc) return <p className="u5-hint">Choose an incident on the left.</p>;
  const disputed = p.members.filter((m) => m.event.disputed).length;
  const link = (i: { local_id: string; label: string }) => (
    <div key={i.local_id}>
      <RefLink to={`/c/${p.code}/analysis/incidents/${encodeURIComponent(i.local_id)}`}><span className="id">{i.local_id}</span></RefLink> {i.label}
    </div>
  );
  return (
    <div className="inc-details">
      <ItemHead label={<span className="id">{inc.local_id}</span>} title={inc.label} />
      <PanelSection title="Incident">
        <PropertyList labelWidth={96}>
          <Prop label="Span">{p.span}</Prop>
          <Prop label="Events">{p.members.length}</Prop>
          <Prop label="Disputed">{disputed ? `${disputed} ${disputed === 1 ? "event" : "events"}` : "None"}</Prop>
          <Prop label="Part of">{inc.parent ? link(inc.parent) : <span className="muted">Not part of another</span>}</Prop>
          <Prop label="Parts">{inc.children.length ? inc.children.map(link) : <span className="muted">None</span>}</Prop>
          <Prop label="Revision"><span className="num">{inc.revision}</span></Prop>
        </PropertyList>
        <p className="an-note">Select an event to see its accounts, people and sources here.</p>
        <Popconfirm
          title={`Delete ${inc.local_id}?`}
          description="The grouping is removed. Its events, accounts and sources are kept; parts become top-level incidents."
          okText="Delete"
          okButtonProps={{ danger: true }}
          onConfirm={p.onDelete}
        >
          <Button danger icon={<DeleteOutlined />} loading={p.deleting}>Delete incident</Button>
        </Popconfirm>
      </PanelSection>
    </div>
  );
}

function SelectedEvent({ event, code, inc, members, ...p }: Omit<Props, "event"> & { event: UseQueryResult<ChronEvent> }) {
  const [adding, setAdding] = useState(false);
  const id = event.data?.id;
  useEffect(() => setAdding(false), [id]);
  if (event.isPending) return <div className="u5-pad"><Skeleton active /></div>;
  if (event.isError) {
    const gone = event.error instanceof ApiError && event.error.status === 404;
    return <Alert type="info" showIcon banner title={gone ? "That event is not visible in this case." : event.error.message} />;
  }
  const known = new Set(members.map((m) => m.event.id));
  return (
    <>
      {inc && (
        <p className="u5-hint">
          {!known.has(event.data.id) && <>Not a member of {inc.local_id}. </>}
          <button type="button" className="tl-link" onClick={() => p.onSelectEvent(undefined)}>Show {inc.local_id} details instead</button>
        </p>
      )}
      <EventDetail
        event={event.data}
        code={code}
        multiCase={p.multiCase}
        others={p.others}
        known={known}
        onOpenSource={p.onOpenSource}
        onAddAccount={() => setAdding(true)}
        onShare={(to) => p.onShare(event.data.id, to)}
        onSelect={p.onSelectEvent}
      />
      {adding && (
        <PanelSection title="Add account">
          <AddAccountForm
            key={event.data.id}
            code={code}
            event={event.data}
            parties={p.parties}
            onDone={() => {
              setAdding(false);
              p.onChanged();
            }}
            onCancel={() => setAdding(false)}
          />
        </PanelSection>
      )}
    </>
  );
}
