import { EditOutlined } from "@caseorg/ui/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Popover, Select } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { incidentApi, writeError, type IncidentDetail, type IncidentSummary } from "./api";
import type { FormContext } from "./MemberForms";

/** The incident's name, dates and summary at the top of the page, and its Edit form. */
export function IncidentHead({ detail, span, eventCount, incidents, ctx, onReload }: {
  detail: IncidentDetail;
  span: string | null;
  eventCount: number;
  incidents: IncidentSummary[];
  ctx: FormContext;
  onReload: () => void;
}) {
  const { message } = AntApp.useApp();
  const [editing, setEditing] = useState(false);
  const [label, setLabel] = useState(detail.label);
  const [summary, setSummary] = useState(detail.summary);
  const [parent, setParent] = useState<string | undefined>(detail.parent?.local_id);
  const save = useMutation({
    mutationFn: () =>
      incidentApi.update(ctx.code, ctx.localId, {
        revision: detail.revision,
        label: label.trim(),
        summary: summary.trim(),
        parent: parent ?? null,
      }),
    onSuccess: () => {
      message.success("Incident saved.");
      setEditing(false);
      ctx.onChanged();
    },
  });
  const stale = save.error instanceof ApiError && save.error.status === 409;
  const startEdit = () => {
    setLabel(detail.label);
    setSummary(detail.summary);
    setParent(detail.parent?.local_id);
    save.reset();
    setEditing(true);
  };
  return (
    <div className="inc-head">
      {editing ? (
        <form
          className="inc-edit"
          aria-label="Edit incident"
          onSubmit={(e) => {
            e.preventDefault();
            if (label.trim()) save.mutate();
          }}
        >
          <PropertyList labelWidth={84}>
            <Prop label="Name">
              <Input aria-label="Incident name" maxLength={300} value={label} onChange={(e) => setLabel(e.target.value)} />
            </Prop>
            <Prop label="Summary">
              <Input.TextArea
                aria-label="Neutral summary"
                autoSize={{ minRows: 2, maxRows: 10 }}
                value={summary}
                onChange={(e) => setSummary(e.target.value)}
                autoFocus
              />
            </Prop>
            <Prop label="Part of">
              <Select
                allowClear
                aria-label="Parent incident"
                placeholder="None"
                value={parent}
                onChange={(v?: string) => setParent(v)}
                options={incidents
                  .filter((i) => i.local_id !== detail.local_id)
                  .map((i) => ({ value: i.local_id, label: `${i.local_id} · ${i.label}` }))}
              />
            </Prop>
          </PropertyList>
          {save.isError && (
            <Alert
              type={stale ? "warning" : "error"}
              showIcon
              title={writeError(save.error)}
              action={
                stale ? (
                  <Button
                        onClick={() => {
                      onReload();
                      setEditing(false);
                    }}
                  >
                    Reload
                  </Button>
                ) : undefined
              }
            />
          )}
          <div className="inc-form-buttons">
            <Button onClick={() => setEditing(false)}>
              Cancel
            </Button>
            <Button type="primary" htmlType="submit" loading={save.isPending} disabled={!label.trim()}>
              Save
            </Button>
          </div>
        </form>
      ) : (
        <>
          <div className="inc-title-line">
            <span className="inc-facts">
              <span className="id">{detail.local_id}</span>
              <span>
                {span ?? "No dated core event yet"} · {eventCount} {eventCount === 1 ? "event" : "events"}
              </span>
              <RecordLinks code={ctx.code} source={`incident:${detail.local_id}`} />
            </span>
            <Button type="text" icon={<EditOutlined />} onClick={startEdit}>Edit</Button>
          </div>
          <h2 className="inc-title">{detail.label}</h2>
          {detail.summary && <p className="inc-prose">{detail.summary}</p>}
          {(detail.parent || detail.children.length > 0) && <PropertyList labelWidth={84}>
            {detail.parent && (
              <Prop label="Part of">
                <Link to={`/c/${ctx.code}/analysis/incidents/${encodeURIComponent(detail.parent.local_id)}`}>
                  <span className="id">{detail.parent.local_id}</span> {detail.parent.label}
                </Link>
              </Prop>
            )}
            {detail.children.length > 0 && (
              <Prop label="Parts">
                {detail.children.map((c) => (
                  <div key={c.local_id}>
                    <Link to={`/c/${ctx.code}/analysis/incidents/${encodeURIComponent(c.local_id)}`}>
                      <span className="id">{c.local_id}</span> {c.label}
                    </Link>
                  </div>
                ))}
              </Prop>
            )}
          </PropertyList>}
          <p className="inc-why-note">
            An incident groups events for review. It is not a finding of cause.{" "}
            <Popover trigger="click" placement="bottom" content={
              <div className="tl-how">
                <p>An incident is a grouping of events for review, not an assumed wrong.</p>
                <p>Roles such as “contributing condition” or “aftermath” are labels given here, not findings of cause.</p>
              </div>
            }>
              <button type="button" className="tl-link">How this works</button>
            </Popover>
          </p>
        </>
      )}
    </div>
  );
}
