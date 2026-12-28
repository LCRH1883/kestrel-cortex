import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { FilterBar, type FacetField } from "@caseorg/ui/lists/FilterBar";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { CheckSquareOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Checkbox, Input, Skeleton } from "antd";
import { useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { ItemTable, type ItemColumn } from "../things/ItemTable";
import { visibleTasks } from "./visibleTasks";
import { taskMenuItems } from "./taskMenus";
import { createTask, deleteTask, getTask, listTasks, updateTask } from "./tasksApi";
import { sourceUrl, TaskSource } from "./taskSource";
import { TaskDue, TaskEditor, TaskPriorityMark } from "./TaskEditor";
import { TurnIntoTaskModal } from "./TurnIntoTaskModal";
import {
  CLOSED_STATUSES,
  PRIORITY_OPTIONS,
  SOURCE_FILTER_OPTIONS,
  type Task,
  type TaskListParams,
  type TaskPriority,
  type TaskSourceKind,
  type TaskStatus,
  type TaskUpdateInput,
} from "./types";
import "./tasks.css";

type StatusView = "open" | "overdue" | "done" | "all";

const FIELDS: FacetField[] = [
  { key: "priority", label: "Priority", section: "Priority", multiple: false, options: PRIORITY_OPTIONS },
  { key: "source", label: "Source", section: "Source", multiple: false, options: SOURCE_FILTER_OPTIONS },
  { key: "analysis", label: "Missing evidence", section: "Missing evidence", multiple: false,
    options: [{ value: "1", label: "Gap tasks only" }] },
];

/** The second line of a row: a state other than "to do", what is missing, and who has it. */
function underTitle(task: Task): string {
  return [
    ["in_progress", "waiting", "not_pursued", "cancelled"].includes(task.status) && task.status_label,
    task.gap_type_label && `Missing evidence: ${task.gap_type_label}`,
    task.assignee && `Assigned to ${task.assignee}`,
  ].filter(Boolean).join(" · ");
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

  const selectedId = Number(params.get("id")) || null;
  // "Missing evidence" filter (?analysis=1): gap tasks only. Kept in the URL so the gaps page can link here.
  const analysisOnly = params.get("analysis") === "1";
  const setAnalysisOnly = (on: boolean) => {
    const next = new URLSearchParams(params);
    if (on) next.set("analysis", "1");
    else next.delete("analysis");
    setParams(next, { replace: true });
  };

  const [view, setView] = useListSetting<StatusView>("TasksPage:view", "open");
  const [priorityFilter, setPriorityFilter] = useListSetting<TaskPriority | "">("TasksPage:priorityFilter", "");
  const [sourceFilter, setSourceFilter] = useListSetting<TaskSourceKind>("TasksPage:sourceFilter", "");
  const [searchText, setSearchText] = useListSetting("TasksPage:searchText", "");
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

  const results = tasksQuery.data?.results ?? [];
  const tools = useListTools(results, {
    Title: t => t.title, "Due date": t => t.due_date, Priority: t => t.priority_label,
    Status: t => t.status, Assignee: t => t.assignee,
  }, "tasks");
  const counts = tasksQuery.data?.counts ?? { open: 0, done: 0, overdue: 0, total: 0 };

  // A linked task outside the current view (e.g. a gap task not pursued, opened from the gaps page) is read on its own.
  const inList = results.find((t) => t.id === selectedId) ?? null;
  const single = useQuery({
    queryKey: ["tasks", code, "one", selectedId],
    queryFn: () => getTask(code, selectedId!),
    enabled: !!code && !!selectedId && tasksQuery.isSuccess && !inList,
    retry: false,
  });
  const selectedTask = inList ?? (single.data && single.data.id === selectedId ? single.data : null);

  const { tasks, pinned } = visibleTasks(tools.rows, selectedTask);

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

  const hasActiveFilters = Boolean(tools.rows.length !== results.length || priorityFilter || sourceFilter || searchText.trim() || analysisOnly);

  const clearFilters = () => {
    tools.clearFilters();
    setPriorityFilter("");
    setSourceFilter("");
    setSearchText("");
    if (analysisOnly) setAnalysisOnly(false);
  };

  const itemMenu = (task: Task) =>
    taskMenuItems(code, task, {
      sourceUrl: sourceUrl(task),
      onOpen: () => selectTask(task.id),
      onToggleDone: () => toggleDone(task),
      onDelete: () => removeTask.mutateAsync(task.id),
      navigate,
      app: { message, modal },
    });

  const columns: ItemColumn<Task>[] = [
    { key: "priority", title: tools.heading("Priority"), width: 100, from: 480, render: (t) => <TaskPriorityMark task={t} /> },
    { key: "about", title: "About", width: 150, from: 600, render: (t) => <TaskSource task={t} /> },
    { key: "due", title: tools.heading("Due date"), width: 130, render: (t) => <TaskDue task={t} /> },
  ];

  const rightPanel = {
    title: "Details",
    label: selectedTask ? `Task #${selectedTask.id}` : "Task details",
    menu: selectedTask ? itemMenu(selectedTask).filter((item) => !("key" in item) || item.key !== "open") : undefined,
    content: selectedTask ? (
      <TaskEditor
        code={code}
        key={selectedTask.id}
        task={selectedTask}
        saving={patchTask.isPending}
        onSave={(data) => patchTask.mutateAsync({ id: selectedTask.id, data })}
      />
    ) : (
      <p className="panel-hint">Choose a task to see and change its details.</p>
    ),
  };

  const views = [
    { key: "open", label: "Open", count: tasksQuery.data?.counts.open },
    { key: "overdue", label: "Overdue", count: tasksQuery.data?.counts.overdue },
    { key: "done", label: "Done", count: tasksQuery.data?.counts.done },
    { key: "all", label: "All", count: tasksQuery.data?.counts.total },
  ];

  return (
    <>
      <PageHeader title="Tasks"
        sub={tasksQuery.data && `${counts.open} open${counts.overdue ? `, ${counts.overdue} overdue` : ""}`}
        actions={<Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setNewModalOpen(true)}>New task</Button>} />
      <PageTabs>
        <ViewTabs label="Tasks" controls="task-list" active={view} onSelect={(key) => setView(key as StatusView)} tabs={views} />
      </PageTabs>
      <Workspace id="tasks" right={rightPanel} reveal={{ right: revealCount }}>
        <FilterBar label="Task filters"
          search={{ value: searchText, onChange: setSearchText, placeholder: "Search tasks", label: "Search tasks" }}
          fields={FIELDS}
          value={{ priority: priorityFilter ? [priorityFilter] : [], source: sourceFilter ? [sourceFilter] : [], analysis: analysisOnly ? ["1"] : [] }}
          onChange={(next, key) => {
            if (key === "priority") setPriorityFilter((next.priority?.[0] ?? "") as TaskPriority | "");
            else if (key === "source") setSourceFilter((next.source?.[0] ?? "") as TaskSourceKind);
            else setAnalysisOnly(!!next.analysis?.length);
          }}
          onClearAll={clearFilters}
          trailing={<>
            <span className="muted num" role="status">{tasks.length} {tasks.length === 1 ? "task" : "tasks"}</span>
            {tools.controls}
          </>} />

        <div className="it-scroll" id="task-list">
          {pinned && tasksQuery.isSuccess && (
            <div role="status" className="task-pinned">
              The open task appears first because it falls outside the current filters.
              <Button size="small" type="link" onClick={() => { setView("all"); clearFilters(); }}>
                Clear filters
              </Button>
            </div>
          )}
          {tasksQuery.isPending ? (
            <div className="task-loading">
              <Skeleton active paragraph={{ rows: 5 }} title={false} />
            </div>
          ) : (
            <ItemTable label="Tasks" className="task-list" nameTitle={tools.heading("Title")} rows={tasks}
              rowKey={(t) => String(t.id)} selected={selectedTask ? String(selectedTask.id) : null}
              name={(t) => <span title={t.title}>{t.title}</span>} sub={underTitle} columns={columns}
              onOpen={(t) => selectTask(t.id)} menu={itemMenu} rightClickOnly menuName={(t) => t.title}
              rowClass={(t) => (CLOSED_STATUSES.includes(t.status) ? "is-done" : "")}
              before={(t) => (
                <Checkbox
                  checked={t.status === "done"}
                  onChange={() => toggleDone(t)}
                  aria-label={`Mark "${t.title}" as ${t.status === "done" ? "to do" : "done"}`}
                />
              )}
              first={
                <div className="task-quick-add">
                  <PlusOutlined aria-hidden />
                  <Input
                    variant="borderless"
                    aria-label="Quick add task"
                    value={quickTitle}
                    onChange={(e) => setQuickTitle(e.target.value)}
                    onPressEnter={handleQuickAdd}
                    placeholder="Add a task… press Enter"
                    disabled={quickAdd.isPending}
                    maxLength={300}
                  />
                </div>
              } />
          )}
          {tasksQuery.isSuccess && tasks.length === 0 && (hasActiveFilters ? (
            <EmptyState title="No tasks match these filters" actions={<Button onClick={clearFilters}>Clear filters</Button>} />
          ) : counts.total === 0 ? (
            <EmptyState icon={<CheckSquareOutlined />} title="No tasks yet"
              actions={<Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setNewModalOpen(true)}>Create first task</Button>}>
              Write down what is left to do. A claim, a file or a comment can also be turned into a task.
            </EmptyState>
          ) : (
            <EmptyState title={view === "overdue" ? "Nothing is overdue" : view === "done" ? "No tasks are done yet" : "No open tasks"} />
          ))}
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
