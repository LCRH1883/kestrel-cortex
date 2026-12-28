import { CheckOutlined, UndoOutlined } from "@caseorg/ui/icons";
import { Button, Input } from "antd";
import { useEffect, useState } from "react";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { RecordLinks } from "../links/RecordLinks";
import { PickProp, TextProp } from "../things/editProps";
import { TaskSources } from "./taskSource";
import {
  GAP_STATUS_OPTIONS,
  PRIORITY_OPTIONS,
  STATUS_OPTIONS,
  type Task,
  type TaskPriority,
  type TaskStatus,
  type TaskUpdateInput,
} from "./types";

const TONE: Partial<Record<TaskStatus, "ok" | "warn" | "info">> = { done: "ok", waiting: "warn", in_progress: "info" };

export function TaskPriorityMark({ task }: { task: Pick<Task, "priority" | "priority_label"> }) {
  return (
    <span className="task-prio">
      <span className={`task-prio-dot prio-${task.priority}`} aria-hidden />
      {task.priority_label}
    </span>
  );
}

/** A task's date; "Overdue" is written beside its mark, never told by red alone. */
export function TaskDue({ task }: { task: Task }) {
  if (!task.due_date) return <span className="muted">No date</span>;
  if (!task.is_overdue) return <span className="num">{formatDate(task.due_date)}</span>;
  return (
    <span className="task-overdue num" title="Overdue">
      <span className="dot m-err" aria-hidden />{formatDate(task.due_date)}<span className="sr-only"> (overdue)</span>
    </span>
  );
}

export function TaskEditor({ code, task, saving, onSave }: {
  code: string;
  task: Task;
  saving: boolean;
  onSave: (data: TaskUpdateInput) => Promise<unknown>;
}) {
  const [title, setTitle] = useState(task.title);
  const [description, setDescription] = useState(task.description);
  const [rationale, setRationale] = useState(task.rationale ?? "");
  // Choosing "Not pursued" without a recorded rationale asks for one first.
  const [askRationale, setAskRationale] = useState(false);
  const isGap = !!task.gap_type;
  const showRationale = isGap || !!task.rationale || task.status === "not_pursued";
  const done = task.status === "done";

  useEffect(() => {
    setTitle(task.title);
    setDescription(task.description);
    setRationale(task.rationale ?? "");
  }, [task.id, task.title, task.description, task.rationale]);

  // The page says what went wrong when a save fails.
  const send = (data: TaskUpdateInput) => { onSave(data).catch(() => undefined); };

  const changeStatus = (status: TaskStatus) => {
    if (status === "not_pursued" && !(task.rationale ?? "").trim() && !rationale.trim()) {
      setAskRationale(true);
      return;
    }
    setAskRationale(false);
    if (status === "not_pursued" && rationale.trim() !== (task.rationale ?? "")) send({ status, rationale: rationale.trim() });
    else send({ status });
  };
  const commitRationale = () => {
    if (rationale.trim() === (task.rationale ?? "")) return;
    if (!rationale.trim() && task.status === "not_pursued") {
      setRationale(task.rationale ?? "");
      return;
    }
    send({ rationale: rationale.trim() });
  };

  const isDirty = title.trim() !== task.title || description !== task.description;
  const commitTextFields = () => {
    const trimmedTitle = title.trim();
    if (!trimmedTitle) {
      setTitle(task.title);
      return;
    }
    if (isDirty) send({ title: trimmedTitle, description });
  };

  return (
    <div className="task-editor">
      <div className="task-editor-head">
        <Input.TextArea
          autoSize
          variant="borderless"
          className="task-editor-title"
          aria-label="Title"
          value={title}
          onChange={(e) => setTitle(e.target.value.replace(/[\r\n]+/g, " "))}
          onBlur={commitTextFields}
          onPressEnter={(e) => {
            if (e.nativeEvent.isComposing) return;
            e.preventDefault();
            e.currentTarget.blur();
          }}
          maxLength={300}
        />
        <div className="task-editor-actions">
          <Button icon={done ? <UndoOutlined aria-hidden /> : <CheckOutlined aria-hidden />} onClick={() => send({ status: done ? "todo" : "done" })}>
            {done ? "Mark to do" : "Mark done"}
          </Button>
          <RecordLinks code={code} source={`task:${task.id}`} />
        </div>
      </div>

      <div className="task-editor-props">
        <PropertyList labelWidth={112}>
          <PickProp<TaskStatus> label="Status" value={task.status} onSave={changeStatus}
            shown={<StatusChip tone={TONE[task.status]}>{task.status_label}</StatusChip>}
            options={isGap || task.status === "not_pursued" ? GAP_STATUS_OPTIONS : STATUS_OPTIONS} />
          {task.gap_type_label && <Prop label="Missing evidence">{task.gap_type_label}</Prop>}
          <PickProp<TaskPriority> label="Priority" value={task.priority} shown={<TaskPriorityMark task={task} />}
            options={PRIORITY_OPTIONS} onSave={(priority) => send({ priority })} />
          <TextProp label="Due date" date value={task.due_date ?? ""} empty="Add a date"
            show={<span className="num">{formatDate(task.due_date)}</span>}
            note={task.is_overdue ? <span className="task-overdue"><span className="dot m-err" aria-hidden />Overdue</span> : undefined}
            onSave={(due) => onSave({ due_date: due || null })} />
          <TextProp label="Assigned to" name="Assignee" value={task.assignee} empty="Unassigned" maxLength={120}
            onSave={(assignee) => onSave({ assignee })} />
        </PropertyList>
      </div>

      {(showRationale || askRationale) && (
        <PanelSection title="Rationale">
          <label className="task-field">
            <span className="task-field-label" id={`task-rationale-${task.id}`}>
              {askRationale
                ? "Why is this not pursued? A rationale is required."
                : "Why it is deferred or not pursued (optional while open)"}
            </span>
            <Input.TextArea
              autoSize={{ minRows: 2 }}
              aria-labelledby={`task-rationale-${task.id}`}
              value={rationale}
              onChange={(e) => setRationale(e.target.value)}
              onBlur={askRationale ? undefined : commitRationale}
              placeholder="Reason for ending the search"
            />
          </label>
          {askRationale && (
            <div className="task-rationale-actions">
              <Button
                type="primary"
                disabled={!rationale.trim()}
                loading={saving}
                onClick={() => {
                  setAskRationale(false);
                  send({ status: "not_pursued", rationale: rationale.trim() });
                }}
              >
                Mark not pursued
              </Button>
              <Button onClick={() => setAskRationale(false)}>Cancel</Button>
            </div>
          )}
        </PanelSection>
      )}

      <PanelSection title="About"><TaskSources task={task} /></PanelSection>

      <PanelSection title="Notes">
        <Input.TextArea
          autoSize={{ minRows: 3 }}
          aria-label="Description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          onBlur={commitTextFields}
          placeholder="Add notes, instructions, or context…"
        />
      </PanelSection>

      <PanelSection title="History">
        <p className="task-history">
          Task #{task.id}, created by {task.created_by}, {formatDate(task.created_at)}.
          {task.completed_at && ` Completed ${formatDate(task.completed_at)}.`}
          {" "}{saving ? "Saving…" : isDirty ? "Not saved yet." : "Changes save when you leave a field."}
        </p>
        {isDirty && <Button size="small" loading={saving} onClick={commitTextFields}>Save</Button>}
      </PanelSection>
    </div>
  );
}
