import { CheckOutlined, EditOutlined } from "@caseorg/ui/icons";
import { Alert, Button } from "antd";
import type { ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { applicationsUrl, documentsUrl, readerUrl, taskUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import type { Requirement } from "./requirementTypes";
import { basisWords, changeWord, orderAndPlace, requirementPath, stateOf, titleOf } from "./requirementWords";

export interface RequirementActions {
  edit: (r: Requirement) => void;
  markDone: (r: Requirement) => void;
  changedBy: (r: Requirement) => void;
  createTask: (r: Requirement) => void;
}

/** A requirement's place, opening the order at that page and paragraph when there is a file to read. */
function PlaceLink({ code, r }: { code: string; r: Requirement }) {
  const { reader } = r.place;
  const words = orderAndPlace(r);
  if (reader) return <RefLink to={readerUrl(code, reader.label, reader.version, reader.page, { anchor: reader.anchor })}>{words}</RefLink>;
  return r.order ? <RefLink to={documentsUrl(code, r.order.family_id)}>{words}</RefLink> : <span className="muted">{words}</span>;
}

/** The Requirement tab: the exact words, who, the date and where it comes from, what it changed, and the task. */
export function RequirementPanel({ code, requirement: r, all, today, act, busy }: {
  code: string;
  requirement: Requirement;
  all: Requirement[];
  today: string;
  act: RequirementActions;
  busy: boolean;
}) {
  const state = stateOf(r, today);
  const later = all.find((x) => x.id === r.changed_by);
  const earlier = all.filter((x) => x.changed_by === r.id);
  const changed = r.state === "changed";
  const other = (x: Requirement, children?: ReactNode) => (
    <RefLink to={requirementPath((id) => applicationsUrl(code, id), x)}>{children ?? orderAndPlace(x)}</RefLink>
  );
  const from = [
    basisWords(r),
    r.due_counted_from && `counted from ${formatDate(r.due_counted_from)}`,
    r.due_basis_note,
  ].filter(Boolean).join(", ");
  return (
    <div className="court-panel">
      <ItemHead
        title={titleOf(r)}
        status={<>
          <StatusChip tone={state.tone}>{state.text}</StatusChip>
          {state.note && <span className="muted">{state.note}</span>}
        </>}
        actions={<>
          {r.state !== "done" && !changed &&
            <Button type="primary" icon={<CheckOutlined aria-hidden />} onClick={() => act.markDone(r)}>Mark as done…</Button>}
          <Button icon={<EditOutlined aria-hidden />} onClick={() => act.edit(r)}>Edit</Button>
        </>}
      >
        {later && (
          <Alert type="info" showIcon className="req-alert"
            title={<>A later order changed this one. Follow {other(later)}{later.due_date && `, due ${formatDate(later.due_date)}`}.</>} />
        )}
        {r.place.warning && <Alert type="warning" showIcon className="req-alert" title={r.place.warning} />}
      </ItemHead>
      <PanelSection title={changed ? "What the earlier order says" : "What the order says"}>
        <blockquote className="req-quote">{r.text}</blockquote>
        <PlaceLink code={code} r={r} />
        {r.place.missing && (
          <p className="req-hint">
            No page and paragraph yet. <Button type="link" size="small" className="apps-link" onClick={() => act.edit(r)}>Add them</Button>
          </p>
        )}
        {["provisional_note", "clerk_note", "transcript"].includes(r.source_quality) &&
          <p className="req-hint">From {{ provisional_note: "a provisional note", clerk_note: "a clerk's note", transcript: "a transcript" }[r.source_quality]}, not the entered order.</p>}
      </PanelSection>
      <PanelSection title="Details">
        <PropertyList>
          <Prop label="Who">{r.bound ? <span className="chip chip--person">{r.bound.name}</span> : <span className="muted">Not chosen</span>}</Prop>
          <Prop label={changed ? "Was due" : "Due"}>
            {formatDate(r.due_date) || <span className="muted">{r.due_basis === "none" ? "No date in the order" : "Date not recorded"}</span>}
            {from && <div className="req-hint">{from}</div>}
            {r.trigger_event && <div className="req-hint">{r.trigger_event}</div>}
          </Prop>
          {changed ? <>
            <Prop label="Changed by">{later ? other(later) : <span className="muted">Not recorded</span>}</Prop>
            <Prop label="How">{changeWord(r.status)}</Prop>
          </> : <>
            <Prop label="Done">{formatDate(r.done_on) || <span className="muted">{r.state === "done" ? "Day not recorded" : "Not recorded"}</span>}</Prop>
            <Prop label="Shown by">
              {r.proof ? <RefLink to={documentsUrl(code, r.proof.family_id)}>{r.proof.title}</RefLink> : <span className="muted">No document chosen</span>}
            </Prop>
          </>}
          <Prop label="Application">
            {r.application ? <RefLink to={applicationsUrl(code, r.application.id)}>{r.application.title}</RefLink>
              : <span className="muted">Made without an application</span>}
          </Prop>
        </PropertyList>
        {changed && <p className="req-hint">Kept as it was recorded. It is not counted and is not sent to the calendar.</p>}
        {r.state === "open" && ["varied", "extended"].includes(r.status) && (
          <Button size="small" onClick={() => act.changedBy(r)}>Say which order changed it</Button>
        )}
      </PanelSection>
      {earlier.length > 0 && (
        <PanelSection title="Changed an earlier order">
          {earlier.map((x) => (
            <div key={x.id} className="req-earlier">
              {other(x)}
              <div className="req-hint">{x.due_date ? `It was due ${formatDate(x.due_date)}. ` : ""}{changeWord(x.status)}.</div>
            </div>
          ))}
        </PanelSection>
      )}
      {(!changed || r.task) && (
        <PanelSection title="Task">
          {r.task ? <>
            <RefLink to={taskUrl(code, r.task.id)}>{r.task.title}</RefLink>{" "}
            <span className="muted">{[r.task.status_label, r.task.due_date && `due ${formatDate(r.task.due_date)}`].filter(Boolean).join(", ")}</span>
            <p className="req-hint">{r.task.status === "done" && r.state === "open"
              ? "Task done. Has the order been met?" : "Finishing the task does not mark the order as met."}</p>
          </> : <Button size="small" loading={busy} onClick={() => act.createTask(r)}>Create task</Button>}
        </PanelSection>
      )}
      {r.notes && <PanelSection title="Notes"><p className="apps-block-text">{r.notes}</p></PanelSection>}
    </div>
  );
}
