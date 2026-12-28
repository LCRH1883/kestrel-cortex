import { CloseOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Popover, Select } from "antd";
import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { thingsApi, type Involvement } from "./api";
import { KindIcon } from "./KindIcon";
import { mergeOptionLabel } from "./thingWords";
import "./things.css";

/**
 * Places and things linked to one chronology event, as outlined chips (shape, name, how it is involved), with
 * "Add place or thing" to link one of the case's things with its involvement.
 */
export function EventThings({ code, eventId }: { code: string; eventId: number }) {
  const client = useQueryClient();
  const key = ["things", code, "event", eventId];
  const links = useQuery({ queryKey: key, queryFn: () => thingsApi.eventThings(code, eventId) });
  const refresh = () => client.invalidateQueries({ queryKey: ["things", code] });
  const unlink = useMutation({ mutationFn: (id: number) => thingsApi.unlink(code, id), onSuccess: refresh });
  const [adding, setAdding] = useState(false);
  const rows = links.data?.links ?? [];
  return (
    <div className="th-event">
      {rows.length === 0 && !links.isPending && <span className="muted">None linked. </span>}
      {rows.map((l) => (
        <span key={l.id} className="chip chip--thing" title={l.note || undefined}>
          <KindIcon kind={l.thing.kind} />
          <Link to={`/c/${encodeURIComponent(code)}/things?thing=${l.thing.id}`}>{l.thing.name}</Link>
          <span className="muted">· {l.involvement_label.toLowerCase()}</span>
          <button type="button" className="th-chip-x" aria-label={`Unlink ${l.thing.name}`}
            onClick={() => unlink.mutate(l.id)}>
            <CloseOutlined aria-hidden />
          </button>
        </span>
      ))}
      <Popover
        trigger="click"
        open={adding}
        onOpenChange={setAdding}
        destroyOnHidden
        content={<AddLink code={code} eventId={eventId} onDone={() => { setAdding(false); refresh(); }} />}
      >
        <Button size="small" type="text" icon={<PlusOutlined />}>Add place or thing</Button>
      </Popover>
      {unlink.isError && <Alert type="error" showIcon title={(unlink.error as Error).message} />}
    </div>
  );
}

function AddLink({ code, eventId, onDone }: { code: string; eventId: number; onDone: () => void }) {
  const fid = useId();
  const list = useQuery({ queryKey: ["things", code], queryFn: () => thingsApi.list(code) });
  const [thingId, setThingId] = useState<number>();
  const [involvement, setInvolvement] = useState<Involvement>("where_it_happened");
  const link = useMutation({
    mutationFn: () => thingsApi.link(code, eventId, thingId!, involvement),
    onSuccess: onDone,
  });
  const things = list.data?.things ?? [];
  return (
    <div className="th-form th-link-form">
      <label htmlFor={`${fid}-thing`}>Place or thing</label>
      <Select id={`${fid}-thing`} size="small" showSearch optionFilterProp="label" value={thingId}
        onChange={setThingId} loading={list.isPending} placeholder="Choose one"
        notFoundContent={<span className="muted">None in this case yet. Add them under People &amp; things.</span>}
        options={things.map((t) => ({ value: t.id, label: mergeOptionLabel(t) }))} />
      <label htmlFor={`${fid}-how`}>How it is involved</label>
      <Select id={`${fid}-how`} size="small" value={involvement} onChange={setInvolvement}
        options={list.data?.involvements ?? []} />
      <Button type="primary" size="small" disabled={!thingId} loading={link.isPending} onClick={() => link.mutate()}>
        Link
      </Button>
      {link.isError && <Alert type="error" showIcon title={(link.error as Error).message} />}
    </div>
  );
}
