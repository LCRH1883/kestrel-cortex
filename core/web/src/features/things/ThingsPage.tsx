import { EnvironmentOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Skeleton } from "antd";
import { useState, type ReactNode } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { keepOpenRow } from "../keepOpenRow";
import { thingsApi, type Thing } from "./api";
import { AddThingModal } from "./AddThingModal";
import { IconMark, ItemTable, type ItemColumn } from "./ItemTable";
import { KindChip, KindIcon } from "./KindIcon";
import { useThingTabs } from "./ThingProfile";
import { filterThings, kindOptions } from "./thingWords";
import "./things.css";

const COLUMNS: ItemColumn<Thing>[] = [
  { key: "kind", title: "Kind", width: 184, render: (t) => <KindChip kind={t.kind} /> },
  { key: "aliases", title: "Other names", from: 600, render: (t) => [t.short_name, ...t.aliases].filter(Boolean).join(", ") },
  { key: "events", title: "Events", width: 76, render: (t) => <span className="num" title={`${t.event_count} events`}>{t.event_count}</span> },
];

/**
 * Investigation › People & things › Places & things: the app's view tabs, one filter bar (search, + Filter Kind: ?kind=)
 * and the list. The open one (?thing=) shows in the details panel: its details, its events, the files that name it, and
 * testimony.
 */
export function ThingsPage({ tabs }: { tabs?: ReactNode } = {}) {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState("");
  const [adding, setAdding] = useState(false);
  const selectedId = Number(params.get("thing")) || undefined;
  const list = useQuery({ queryKey: ["things", code], queryFn: () => thingsApi.list(code), enabled: !!code });
  const things = list.data?.things ?? [];
  const selected = things.find((t) => t.id === selectedId);
  const kind = params.get("kind") ?? "";
  const found = filterThings(things, q, kind);
  const rows = keepOpenRow(things, found, (t) => t.id === selectedId);
  const setParam = (key: string, value?: string) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (value) next.set(key, value);
      else next.delete(key);
      return next;
    });
  const select = (id?: number) => setParam("thing", id ? String(id) : undefined);
  const panel = useThingTabs({ code, thing: selected, others: things, onGone: () => select() });
  const add = <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setAdding(true)}>Add place or thing</Button>;
  const none = list.isSuccess && !things.length;

  return (
    <Workspace id="things" limits={{ right: { def: 348, min: 280, max: 560 } }} reveal={{ right: selected?.id }}
      right={panel ?? {
        title: "Details", label: "Kind, names, address and notes",
        content: <p className="panel-hint">{selectedId && list.isSuccess ? "This one is not in this case." : "Choose a place or thing to see its details."}</p>,
      }}>
      <PageHeader title="People & things"
        sub={list.data && `${things.length} ${things.length === 1 ? "place or thing" : "places and things"} in this case`}
        actions={none ? undefined : add} />
      <PageTabs>{tabs}</PageTabs>
      {list.isError && <div className="panel-pad"><Alert type="error" showIcon title="Could not load the places and things." /></div>}
      {none ? (
        <EmptyState icon={<EnvironmentOutlined />} title="No places or things yet" actions={add}>
          Add a place, an object or a document you do not hold, then link it to events to see where things happened.
        </EmptyState>
      ) : !list.isError && (
        <>
          <FilterBar label="Place and thing filters"
            search={{ value: q, onChange: setQ, label: "Find a place or thing", placeholder: "Find by name" }}
            fields={[{ key: "kind", label: "Kind", multiple: false, options: kindOptions(things) }]}
            value={{ kind: kind ? [kind] : [] }} onChange={(next) => setParam("kind", next.kind?.[0])}
            onClearAll={() => { setQ(""); setParam("kind"); }}
            trailing={<span className="muted num" role="status">{found.length} of {things.length}</span>} />
          <div className="it-scroll">
            {list.isPending ? <div className="panel-pad"><Skeleton active title={false} paragraph={{ rows: 5 }} /></div> : (
              <ItemTable label="Places and things" nameTitle="Name" rows={rows} rowKey={(t) => String(t.id)}
                selected={selected ? String(selected.id) : null} name={(t) => t.name} sub={(t) => t.address}
                icon={(t) => <IconMark><KindIcon kind={t.kind} /></IconMark>} columns={COLUMNS} onOpen={(t) => select(t.id)} />
            )}
            {list.isSuccess && !rows.length && <EmptyState title={`Nothing matches${q ? ` “${q}”` : ""}`} />}
          </div>
        </>
      )}
      <AddThingModal open={adding} code={code} kinds={list.data?.kinds ?? []} onClose={() => setAdding(false)}
        onCreated={(id) => select(id)} />
    </Workspace>
  );
}
