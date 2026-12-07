import { LinkOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Input, Segmented, Select } from "antd";
import { useEffect, useId, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import type { GapRow, GapTaskRef } from "../insights/types";
import { errorText, gapsApi, gapsKeys, type GapTaskIn } from "./api";
import { TargetText } from "./TargetText";

type Action = "todo" | "waiting" | "not_pursued";

const ACTIONS: { value: Action; label: string; button: string }[] = [
  { value: "todo", label: "Create task", button: "Create task" },
  { value: "waiting", label: "Defer", button: "Defer with a task" },
  { value: "not_pursued", label: "Not pursued", button: "Record as not pursued" },
];

const PRIORITIES = [
  { value: "urgent", label: "Urgent" },
  { value: "high", label: "High" },
  { value: "normal", label: "Normal" },
  { value: "low", label: "Low" },
];

const tasksHref = (code: string, id: number) => `/c/${encodeURIComponent(code)}/tasks?analysis=1&id=${id}`;

/** Right panel "Gap" tab: what the gap is about and its task (create, defer or record as not pursued). */
export function GapPane({ code, gap, onChanged }: { code: string; gap: GapRow | null; onChanged: () => void }) {
  if (!gap) {
    return (
      <div className="an-pad gp-pane">
        <p className="an-none">Select a gap to see what it is about and to turn it into a task, defer it or record it as not pursued.</p>
      </div>
    );
  }
  return (
    <div className="gp-pane">
      <PanelSection title="Gap">
        <div className="an-pad">
          <div className="an-title">{gap.type_label}</div>
          <p className="gp-message">{gap.message}</p>
          <PropertyList labelWidth={92}>
            <Prop label="About">
              {gap.target.href ? (
                <Link to={gap.target.href}>
                  <LinkOutlined aria-hidden /> <TargetText t={gap.target} />
                </Link>
              ) : (
                <TargetText t={gap.target} />
              )}
            </Prop>
            <Prop label="Allegation">{gap.claim ?? null}</Prop>
            <Prop label="Gap key">
              <code className="gp-key">{gap.key}</code>
            </Prop>
          </PropertyList>
          <p className="an-note">A workflow prompt, not a conclusion: it says what is not yet recorded or reviewed.</p>
        </div>
      </PanelSection>
      <PanelSection title="Task">
        {gap.task ? (
          <ExistingTask code={code} task={gap.task} />
        ) : (
          <TaskForm key={gap.key} code={code} gap={gap} onChanged={onChanged} />
        )}
      </PanelSection>
    </div>
  );
}

function ExistingTask({ code, task }: { code: string; task: GapTaskRef }) {
  return (
    <div className="an-pad">
      <PropertyList labelWidth={92}>
        <Prop label="Task">{task.title}</Prop>
        <Prop label="Status">
          <span className="gp-status">{task.status_label}</span>
        </Prop>
        <Prop label="Priority">{task.priority ? task.priority[0].toUpperCase() + task.priority.slice(1) : null}</Prop>
        {task.rationale && <Prop label="Rationale">{task.rationale}</Prop>}
      </PropertyList>
      <div className="an-actions">
        <Link to={tasksHref(code, task.id)}>Open in Tasks</Link>
        <span className="cl-meta">Change or close it on the Tasks page.</span>
      </div>
    </div>
  );
}

function TaskForm({ code, gap, onChanged }: { code: string; gap: GapRow; onChanged: () => void }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [action, setAction] = useState<Action>("todo");
  const [title, setTitle] = useState("");
  const [priority, setPriority] = useState<NonNullable<GapTaskIn["priority"]>>("normal");
  const [due, setDue] = useState("");
  const [rationale, setRationale] = useState("");
  const [error, setError] = useState<string | null>(null);
  const ids = { title: useId(), rationale: useId(), due: useId(), err: useId() };
  const needsRationale = action !== "todo";

  useEffect(() => setError(null), [action]);

  const create = useMutation({
    mutationFn: () =>
      gapsApi.createTask(code, {
        key: gap.key,
        title: title.trim() || undefined,
        priority,
        status: action,
        rationale: needsRationale ? rationale.trim() : undefined,
        due_date: due || null,
      }),
    onSuccess: (t) => {
      message.success(action === "not_pursued" ? "Recorded as not pursued." : `Task created: ${t.title}`);
      qc.invalidateQueries({ queryKey: gapsKeys.all(code) });
      qc.invalidateQueries({ queryKey: ["tasks", code] });
      onChanged();
    },
    onError: (e: Error) => {
      if (e instanceof ApiError && e.status === 409) {
        message.info("A task already exists for this gap. It is shown now.");
        qc.invalidateQueries({ queryKey: gapsKeys.all(code) });
        onChanged();
        return;
      }
      if (e instanceof ApiError && e.status === 404) {
        setError("This gap is no longer current (it may have been resolved). The list has been refreshed.");
        qc.invalidateQueries({ queryKey: gapsKeys.all(code) });
        return;
      }
      setError(errorText(e, "gap task"));
    },
  });

  function submit() {
    if (needsRationale && !rationale.trim()) {
      setError(
        action === "not_pursued"
          ? "Give a rationale: why is this gap not pursued?"
          : "Give a rationale: why is this gap deferred?",
      );
      return;
    }
    setError(null);
    create.mutate();
  }

  const current = ACTIONS.find((a) => a.value === action)!;
  return (
    <div className="an-form gp-form">
      <Segmented
        size="small"
        aria-label="What to do with this gap"
        value={action}
        onChange={(v) => setAction(v as Action)}
        options={ACTIONS.map((a) => ({ value: a.value, label: a.label }))}
      />
      <p className="an-note">
        {action === "todo" && "Creates an open task linked to this gap."}
        {action === "waiting" && "Creates a waiting task with your rationale; the gap stays listed as open."}
        {action === "not_pursued" && "Closes the gap as not pursued. The rationale is kept with the task."}
      </p>
      <label className="gp-field">
        <span id={ids.title}>Title (optional — a neutral default names the record)</span>
        <Input size="small" aria-labelledby={ids.title} value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} />
      </label>
      {action !== "not_pursued" && (
        <div className="gp-row">
          <label className="gp-field">
            <span>Priority</span>
            <Select
              size="small"
              aria-label="Task priority"
              value={priority}
              onChange={setPriority}
              options={PRIORITIES}
              style={{ width: 120 }}
            />
          </label>
          <label className="gp-field">
            <span id={ids.due}>Due date</span>
            <input type="date" className="gp-date" aria-labelledby={ids.due} value={due} onChange={(e) => setDue(e.target.value)} />
          </label>
        </div>
      )}
      {needsRationale && (
        <label className="gp-field">
          <span id={ids.rationale}>Rationale (required)</span>
          <Input.TextArea
            rows={3}
            aria-labelledby={ids.rationale}
            aria-required
            aria-invalid={!!error && !rationale.trim()}
            aria-describedby={error ? ids.err : undefined}
            value={rationale}
            onChange={(e) => setRationale(e.target.value)}
            placeholder={action === "not_pursued" ? "e.g. Covered by the witness statement; no further search planned." : "e.g. Waiting for disclosure."}
          />
        </label>
      )}
      {error && (
        <p className="gp-error" id={ids.err} role="alert">
          {error}
        </p>
      )}
      <div className="an-actions">
        <Button size="small" type="primary" loading={create.isPending} onClick={submit}>
          {current.button}
        </Button>
      </div>
    </div>
  );
}
