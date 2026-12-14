import { RecordLinks } from "../links/RecordLinks";
import {
  CheckSquareOutlined,
  DeleteOutlined,
  LinkOutlined,
  PlusOutlined,
  SearchOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Checkbox, Input, Popconfirm, Select, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { claimUrl, correspondenceUrl, draftUrl, propositionUrl, readerUrl } from "@caseorg/ui/links/urls";
import { ListRow, PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { taskMenuItems } from "./taskMenus";
import { createTask, deleteTask, getTask, listTasks, updateTask } from "./tasksApi";
import { TurnIntoTaskModal } from "./TurnIntoTaskModal";
import {
  CLOSED_STATUSES,
  GAP_STATUS_OPTIONS,
  PRIORITY_OPTIONS,
  SOURCE_FILTER_OPTIONS,
  STATUS_OPTIONS,
  type Task,
  type TaskListParams,
  type TaskPriority,
  type TaskSourceKind,
  type TaskStatus,
  type TaskUpdateInput,
} from "./types";
import "./tasks.css";
import { formatDate } from "@caseorg/ui/time/zoneTime";

type StatusView = "open" | "overdue" | "done" | "all";

/** Where a task's source lives when the server gave no `source_url`: built from the ids it carries. */
function derivedSourceUrl(task: Task): string | null {
  const code = task.proceeding;
  if (!code) return null;
  const claim = task.claim_local_id ? claimUrl(code, task.claim_local_id) : null;
  const evidence = task.evidence_label ? readerUrl(code, task.evidence_label, null, null, { anchor: task.anchor_id }) : null;
  const draft = task.draft_id != null ? draftUrl(code, task.draft_id) : null;
  const corr = task.correspondence_label ? correspondenceUrl(code, task.correspondence_label) : null;
  const byKind: Partial<Record<TaskSourceKind, string | null>> = {
    claim,
    evidence,
    snippet: evidence,
    comment: evidence,
    draft,
    correspondence: corr,
  };
  return byKind[task.source_kind] ?? claim ?? evidence ?? draft ?? corr;
}

/**
 * Where a task's source opens. An analysis gap on a proposition ("P8") opens that proposition in the
 * matrix; otherwise the server's `source_url`, else a URL built from the ids the task carries.
 */
function sourceUrl(task: Task): string | null {
  if (task.target_kind === "prop" && task.proceeding && /^P\d+$/.test(task.source_label)) {
    return propositionUrl(task.proceeding, task.source_label);
  }
  return task.source_url || derivedSourceUrl(task);
}

/** The source chip, as a link when the task carries enough to locate its source. */
function SourceChip({ task }: { task: Task }) {
  const url = sourceUrl(task);
  if (!url) return <span className="task-source-chip">{task.source_label}</span>;
  return (
    <RefLink to={url} className="task-source-chip is-link" title={`Open ${task.source_label}`}>
      <LinkOutlined aria-hidden />
      <span className="task-source-text">{task.source_label}</span>
    </RefLink>
  );
}

/** "Overdue" written beside its mark, never red text alone. */
function OverdueMark({ className = "" }: { className?: string }) {
  return (
    <span className={`task-overdue-mark ${className}`}>
      <span className="dot m-err" aria-hidden />
      Overdue
    </span>
  );
}

export function TasksPage() {
  const { code = "" } = useParams();
  return <TasksWorkspace key={code} code={code} />;
}

function TasksWorkspace({ code }: { code: string }) {
  const qc = useQueryClient();
  const { message, modal } = AntApp.useApp();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const { bind, menu } = useContextMenuAt();

  const selectedId = Number(params.get("id")) || null;
  // "Analysis gaps" filter (?analysis=1): gap tasks only. Kept in the URL so the gaps page can link here.
  const analysisOnly = params.get("analysis") === "1";
  const setAnalysisOnly = (on: boolean) => {
    const next = new URLSearchParams(params);
    if (on) next.set("analysis", "1");
    else next.delete("analysis");
    setParams(next, { replace: true });
  };

  const [view, setView] = useState<StatusView>("open");
  const [priorityFilter, setPriorityFilter] = useState<TaskPriority | "">("");
  const [sourceFilter, setSourceFilter] = useState<TaskSourceKind>("");
  const [searchText, setSearchText] = useState("");
  const [quickTitle, setQuickTitle] = useState("");
  const [newModalOpen, setNewModalOpen] = useState(false);
  const [revealCount, setRevealCount] = useState(0);

  const queryParams: TaskListParams = {
    status: view === "overdue" ? "open" : view,
    overdue: view === "overdue" ? true : undefined,
    priority: priorityFilter || undefined,
    source_kind: sourceFilter || undefined,
    q: searchText.trim() || undefined,
    analysis: analysisOnly || undefined,
  };

  const tasksQuery = useQuery({
    queryKey: ["tasks", code, queryParams],
    queryFn: () => listTasks(code, queryParams),
    enabled: !!code,
  });

  const tasks = tasksQuery.data?.results ?? [];
  const counts = tasksQuery.data?.counts ?? { open: 0, done: 0, overdue: 0, total: 0 };

  // A linked task outside the current view (e.g. a gap task not pursued, opened from the gaps page) is read on its own.
  const inList = tasks.find((t) => t.id === selectedId) ?? null;
  const single = useQuery({
    queryKey: ["tasks", code, "one", selectedId],
    queryFn: () => getTask(code, selectedId!),
    enabled: !!code && !!selectedId && tasksQuery.isSuccess && !inList,
    retry: false,
  });
  const selectedTask = inList ?? (single.data && single.data.id === selectedId ? single.data : null);

  const selectTask = (taskId: number | null) => {
    const next = new URLSearchParams(params);
    if (taskId) {
      next.set("id", String(taskId));
      setRevealCount((n) => n + 1);
    } else {
      next.delete("id");
    }
    setParams(next, { replace: true });
  };

  const quickAdd = useMutation({
    mutationFn: (title: string) => createTask(code, { title }),
    onSuccess: (created) => {
      setQuickTitle("");
      qc.invalidateQueries({ queryKey: ["tasks", code] });
      selectTask(created.id);
    },
    onError: (e: Error) => message.error(e.message),
  });

  const patchTask = useMutation({
    mutationFn: ({ id, data }: { id: number; data: TaskUpdateInput }) => updateTask(code, id, data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["tasks", code] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const removeTask = useMutation({
    mutationFn: (id: number) => deleteTask(code, id),
    onSuccess: (_, id) => {
      qc.invalidateQueries({ queryKey: ["tasks", code] });
      if (selectedId === id) selectTask(null);
      message.success("Task deleted");
    },
    onError: (e: Error) => message.error(e.message),
  });

  const handleQuickAdd = () => {
    const trimmed = quickTitle.trim();
    if (!trimmed || quickAdd.isPending) return;
    quickAdd.mutate(trimmed);
  };

  const toggleDone = (task: Task) => {
    const nextStatus: TaskStatus = task.status === "done" ? "todo" : "done";
    patchTask.mutate({ id: task.id, data: { status: nextStatus } });
  };

  const hasActiveFilters = Boolean(priorityFilter || sourceFilter || searchText.trim() || analysisOnly);

  const clearFilters = () => {
    setPriorityFilter("");
    setSourceFilter("");
    setSearchText("");
    if (analysisOnly) setAnalysisOnly(false);
  };

  const leftPanel = {
    title: "Tasks",
    content: (
      <>
        <PanelSection title="Views">
          <ListRow
            selected={view === "open"}
            title="Open"
            trailing={<span className="num">{counts.open}</span>}
            onClick={() => setView("open")}
          />
          <ListRow
            selected={view === "overdue"}
            title={
              counts.overdue > 0 ? (
                <span className="task-filter-label">
                  <span className="dot m-err" aria-hidden />
                  Overdue
                </span>
              ) : (
                "Overdue"
              )
            }
            trailing={
              <span className={`num${counts.overdue > 0 ? " task-overdue-text" : ""}`}>{counts.overdue}</span>
            }
            onClick={() => setView("overdue")}
          />
          <ListRow
            selected={view === "done"}
            title="Done"
            trailing={<span className="num">{counts.done}</span>}
            onClick={() => setView("done")}
          />
          <ListRow
            selected={view === "all"}
            title="All"
            trailing={<span className="num">{counts.total}</span>}
            onClick={() => setView("all")}
          />
        </PanelSection>

        <PanelSection title="Search">
          <div className="task-filter-pad">
            <Input
              size="small"
              allowClear
              prefix={<SearchOutlined className="task-muted-icon" />}
              placeholder="Filter tasks…"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
            />
          </div>
        </PanelSection>

        <PanelSection title="Priority">
          <ListRow
            selected={priorityFilter === ""}
            title="All priorities"
            onClick={() => setPriorityFilter("")}
          />
          {PRIORITY_OPTIONS.map((p) => (
            <ListRow
              key={p.value}
              selected={priorityFilter === p.value}
              title={
                <span className="task-filter-label">
                  <span className={`task-prio-dot prio-${p.value}`} aria-hidden />
                  {p.label}
                </span>
              }
              onClick={() => setPriorityFilter(priorityFilter === p.value ? "" : p.value)}
            />
          ))}
        </PanelSection>

        <PanelSection title="Source">
          <ListRow
            selected={sourceFilter === "" && !analysisOnly}
            title="All sources"
            onClick={() => {
              setSourceFilter("");
              setAnalysisOnly(false);
            }}
          />
          {SOURCE_FILTER_OPTIONS.map((s) => (
            <ListRow
              key={s.value}
              selected={sourceFilter === s.value}
              title={s.label}
              onClick={() => setSourceFilter(sourceFilter === s.value ? "" : s.value)}
            />
          ))}
          <ListRow
            selected={analysisOnly}
            title="Analysis gaps"
            meta="Gap tasks only"
            onClick={() => setAnalysisOnly(!analysisOnly)}
          />
        </PanelSection>
      </>
    ),
  };

  const rightPanel = {
    title: selectedTask ? `Task #${selectedTask.id}` : "Task details",
    content: selectedTask ? (
      <TaskEditor
        code={code}
        key={selectedTask.id}
        task={selectedTask}
        saving={patchTask.isPending}
        deleting={removeTask.isPending}
        onSave={(data) => patchTask.mutate({ id: selectedTask.id, data })}
        onDelete={() => removeTask.mutate(selectedTask.id)}
      />
    ) : (
      <div className="task-empty-detail">
        <CheckSquareOutlined className="task-empty-icon" />
        <p>Select a task to inspect or edit its details.</p>
      </div>
    ),
  };

  return (
    <>
      <Workspace id="tasks" left={leftPanel} right={rightPanel} reveal={{ right: revealCount }}>
        <Toolbar>
          <Button
            type="primary"
            size="small"
            icon={<PlusOutlined />}
            onClick={() => setNewModalOpen(true)}
          >
            New task
          </Button>
          <div className="task-quick-add">
            <Input
              size="small"
              value={quickTitle}
              onChange={(e) => setQuickTitle(e.target.value)}
              onPressEnter={handleQuickAdd}
              placeholder="Quick add task… press Enter"
              disabled={quickAdd.isPending}
              maxLength={300}
            />
          </div>
          {hasActiveFilters && (
            <Button size="small" type="link" onClick={clearFilters}>
              Clear filters
            </Button>
          )}
          <span className="task-toolbar-count num">
            {tasks.length} {tasks.length === 1 ? "task" : "tasks"}
          </span>
        </Toolbar>

        <div className="task-list-scroll">
          {tasksQuery.isPending ? (
            <div className="task-loading">
              <Skeleton active paragraph={{ rows: 5 }} title={false} />
            </div>
          ) : tasks.length === 0 ? (
            <div className="task-empty-list">
              <p>No tasks match the current view.</p>
              {hasActiveFilters ? (
                <Button size="small" onClick={clearFilters}>
                  Clear filters
                </Button>
              ) : (
                <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setNewModalOpen(true)}>
                  Create first task
                </Button>
              )}
            </div>
          ) : (
            <div className="task-list" role="list">
              {menu}
              {tasks.map((task) => {
                const isDone = CLOSED_STATUSES.includes(task.status);
                const isSelected = task.id === selectedId;
                return (
                  <div
                    key={task.id}
                    role="listitem"
                    className={`task-row${isSelected ? " is-selected" : ""}${isDone ? " is-done" : ""}`}
                    {...bind(() =>
                      taskMenuItems(code, task, {
                        sourceUrl: sourceUrl(task),
                        onOpen: () => selectTask(task.id),
                        onToggleDone: () => toggleDone(task),
                        onDelete: () => removeTask.mutateAsync(task.id),
                        navigate,
                        app: { message, modal },
                      }),
                    )}
                  >
                    <span className="task-row-check">
                      <Checkbox
                        checked={task.status === "done"}
                        onChange={() => toggleDone(task)}
                        aria-label={`Mark "${task.title}" as ${task.status === "done" ? "to do" : "done"}`}
                      />
                    </span>

                    <span
                      className={`task-prio-dot prio-${task.priority}`}
                      role="img"
                      title={`Priority: ${task.priority_label}`}
                      aria-label={`Priority: ${task.priority_label}`}
                    />

                    {/* The title is the row's button, stretched over the row; links and the checkbox sit above it. */}
                    <button
                      type="button"
                      className="task-row-title task-row-hit"
                      aria-current={isSelected ? "true" : undefined}
                      onClick={() => selectTask(task.id)}
                    >
                      {task.title}
                    </button>

                    {(task.priority === "urgent" || task.priority === "high") && (
                      <span className={`task-prio-tag prio-${task.priority}`}>{task.priority_label}</span>
                    )}

                    {task.status === "in_progress" && (
                      <span className="task-status-tag status-in_progress">In progress</span>
                    )}
                    {task.status === "waiting" && (
                      <span className="task-status-tag status-waiting">Waiting</span>
                    )}
                    {task.status === "not_pursued" && (
                      <span className="task-status-tag status-not_pursued" title={task.rationale || undefined}>
                        Not pursued
                      </span>
                    )}
                    {task.gap_type_label && (
                      <span className="task-gap-tag" title={`Analysis gap: ${task.gap_type_label}`}>
                        {task.gap_type_label}
                      </span>
                    )}

                    {task.source_label && <SourceChip task={task} />}

                    {task.assignee && <span className="task-assignee">{task.assignee}</span>}

                    {task.due_date && (
                      <span className={`task-due num${task.is_overdue ? " is-overdue" : ""}`}>
                        {task.is_overdue && <OverdueMark />}
                        {task.due_date}
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </Workspace>

      <TurnIntoTaskModal
        code={code}
        open={newModalOpen}
        onClose={() => setNewModalOpen(false)}
        onCreated={(created) => selectTask(created.id)}
      />
    </>
  );
}

function TaskEditor({
  code,
  task,
  saving,
  deleting,
  onSave,
  onDelete,
}: {
  code: string;
  task: Task;
  saving: boolean;
  deleting: boolean;
  onSave: (data: TaskUpdateInput) => void;
  onDelete: () => void;
}) {
  const [title, setTitle] = useState(task.title);
  const [description, setDescription] = useState(task.description);
  const [assignee, setAssignee] = useState(task.assignee);
  const [dueDate, setDueDate] = useState(task.due_date ?? "");
  const [rationale, setRationale] = useState(task.rationale ?? "");
  // Choosing "Not pursued" without a recorded rationale asks for one first.
  const [askRationale, setAskRationale] = useState(false);
  const isGap = !!task.gap_type;
  const showRationale = isGap || !!task.rationale || task.status === "not_pursued";

  useEffect(() => {
    setTitle(task.title);
    setDescription(task.description);
    setAssignee(task.assignee);
    setDueDate(task.due_date ?? "");
    setRationale(task.rationale ?? "");
  }, [task.id, task.title, task.description, task.assignee, task.due_date, task.rationale]);

  const changeStatus = (status: TaskStatus) => {
    if (status === "not_pursued" && !(task.rationale ?? "").trim() && !rationale.trim()) {
      setAskRationale(true);
      return;
    }
    setAskRationale(false);
    if (status === "not_pursued" && rationale.trim() !== (task.rationale ?? "")) onSave({ status, rationale: rationale.trim() });
    else onSave({ status });
  };
  const commitRationale = () => {
    if (rationale.trim() === (task.rationale ?? "")) return;
    if (!rationale.trim() && task.status === "not_pursued") {
      setRationale(task.rationale ?? "");
      return;
    }
    onSave({ rationale: rationale.trim() });
  };

  const isDirty =
    title.trim() !== task.title ||
    description !== task.description ||
    assignee.trim() !== task.assignee ||
    (dueDate || null) !== task.due_date;

  const commitTextFields = () => {
    const trimmedTitle = title.trim();
    if (!trimmedTitle) {
      setTitle(task.title);
      return;
    }
    if (!isDirty) return;
    onSave({
      title: trimmedTitle,
      description,
      assignee: assignee.trim(),
      due_date: dueDate || null,
    });
  };

  return (
    <div className="task-editor">
      <label className="task-field task-editor-title">
        <span className="task-field-label">Title</span>
        <Input.TextArea
          autoSize
          value={title}
          onChange={(e) => setTitle(e.target.value.replace(/[\r\n]+/g, " "))}
          onBlur={commitTextFields}
          onPressEnter={(e) => {
            if (e.nativeEvent.isComposing) return;
            e.preventDefault();
            commitTextFields();
          }}
          maxLength={300}
        />
      </label>

      <PanelSection title="Properties" extra={<RecordLinks code={code} source={`task:${task.id}`} />}>
        <PropertyList labelWidth={84}>
          <Prop label="Status">
            <Select
              aria-label="Status"
              value={task.status}
              onChange={changeStatus}
              options={isGap || task.status === "not_pursued" ? GAP_STATUS_OPTIONS : STATUS_OPTIONS}
              style={{ width: "100%" }}
            />
          </Prop>
          {task.gap_type_label && <Prop label="Analysis gap">{task.gap_type_label}</Prop>}
          <Prop label="Priority">
            <Select
              aria-label="Priority"
              value={task.priority}
              onChange={(priority) => onSave({ priority })}
              options={PRIORITY_OPTIONS}
              style={{ width: "100%" }}
            />
          </Prop>
          <Prop label="Due date">
            <div className="task-due-editor">
              <input
                type="date"
                className="task-date-input"
                aria-label="Due date"
                value={dueDate}
                onChange={(e) => {
                  const next = e.target.value;
                  setDueDate(next);
                  onSave({ due_date: next || null });
                }}
              />
              {task.is_overdue && <OverdueMark className="task-overdue-pill" />}
            </div>
          </Prop>
          <Prop label="Assignee">
            <Input
              aria-label="Assignee"
              value={assignee}
              onChange={(e) => setAssignee(e.target.value)}
              onBlur={commitTextFields}
              onPressEnter={commitTextFields}
              placeholder="Unassigned"
              maxLength={120}
            />
          </Prop>
        </PropertyList>
      </PanelSection>

      {(showRationale || askRationale) && (
        <PanelSection title="Rationale">
          <label className="task-field">
            <span className="task-field-label" id={`task-rationale-${task.id}`}>
              {askRationale
                ? "Why is this not pursued? A rationale is required."
                : "Why it is deferred or not pursued (optional while open)"}
            </span>
            <Input.TextArea
              rows={3}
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
                  onSave({ status: "not_pursued", rationale: rationale.trim() });
                }}
              >
                Mark not pursued
              </Button>
              <Button onClick={() => setAskRationale(false)}>
                Cancel
              </Button>
            </div>
          )}
        </PanelSection>
      )}

      {!!task.review_sources?.length && <PanelSection title="Review sources">
        {task.review_sources.map((source) => <RefLink key={source.url} to={source.url} className="task-source-link-row">
          <LinkOutlined aria-hidden /> {source.label}
        </RefLink>)}
      </PanelSection>}
      {(task.source_url || (!task.review_sources?.length && task.source_label)) && (
        <PanelSection title="Linked source">
          {sourceUrl(task) ? (
            <RefLink to={sourceUrl(task)!} className="task-source-link-row" title={`Open ${task.source_label || "the source"}`}>
              <LinkOutlined aria-hidden />
              <span className="task-source-link-label">{task.source_label || task.source_url}</span>
              {task.source_kind && <span className="task-source-kind">{task.source_kind}</span>}
            </RefLink>
          ) : (
            <SourceChip task={task} />
          )}
        </PanelSection>
      )}

      <PanelSection title="Description">
        <Input.TextArea
          rows={6}
          aria-label="Description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          onBlur={commitTextFields}
          placeholder="Add notes, instructions, or context…"
        />
      </PanelSection>

      <PanelSection title="Details" defaultOpen={false}>
        <PropertyList labelWidth={84}>
          <Prop label="Created by">{task.created_by}</Prop>
          <Prop label="Created">{formatDate(task.created_at)}</Prop>
          {task.completed_at && <Prop label="Completed">{formatDate(task.completed_at)}</Prop>}
        </PropertyList>
      </PanelSection>

      <div className="task-editor-footer">
        <Button type="primary" disabled={!isDirty} loading={saving} onClick={commitTextFields}>
          Save
        </Button>
        <Popconfirm
          title="Delete this task?"
          okText="Delete"
          okButtonProps={{ danger: true }}
          onConfirm={onDelete}
        >
          <Button danger type="text" icon={<DeleteOutlined />} loading={deleting}>
            Delete
          </Button>
        </Popconfirm>
      </div>
    </div>
  );
}
