import { LinkOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Input, Modal, Select } from "antd";
import { useState } from "react";
import { createTask } from "./tasksApi";
import {
  PRIORITY_OPTIONS,
  type Task,
  type TaskCreateInput,
  type TaskPriority,
  type TurnIntoTaskDefaults,
} from "./types";
import "./tasks.css";

export interface TurnIntoTaskModalProps {
  code: string;
  open: boolean;
  onClose: () => void;
  defaults?: TurnIntoTaskDefaults;
  onCreated?: (task: Task) => void;
}

function displaySourceBadge(defaults?: TurnIntoTaskDefaults): string {
  if (!defaults) return "";
  if (defaults.source_label) return defaults.source_label;
  if (defaults.correspondence_label) return defaults.correspondence_label;
  if (defaults.evidence_label) return defaults.evidence_label;
  if (defaults.claim_local_id) return defaults.claim_local_id;
  if (defaults.draft_id) return `Note #${defaults.draft_id}`;
  if (defaults.comment_id) return `Comment #${defaults.comment_id}`;
  return "";
}

export function TurnIntoTaskModal({ code, open, onClose, defaults, onCreated }: TurnIntoTaskModalProps) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();

  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [priority, setPriority] = useState<TaskPriority>("normal");
  const [dueDate, setDueDate] = useState("");
  const [assignee, setAssignee] = useState("");

  // Fill the fields from `defaults` only when the dialog opens. Callers build `defaults` inline, so a
  // parent re-render (e.g. a message view polling while an attachment is processed) must not wipe
  // what the user has typed.
  const [wasOpen, setWasOpen] = useState(false);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setTitle(defaults?.title ?? "");
      setDescription(defaults?.description ?? "");
      setPriority(defaults?.priority ?? "normal");
      setDueDate(defaults?.due_date ?? "");
      setAssignee(defaults?.assignee ?? "");
    }
  }

  const create = useMutation({
    mutationFn: (payload: TaskCreateInput) => createTask(code, payload),
    onSuccess: (task) => {
      qc.invalidateQueries({ queryKey: ["tasks", code] });
      message.success("Task created");
      onCreated?.(task);
      onClose();
    },
    onError: (e: Error) => message.error(e.message),
  });

  const handleSubmit = () => {
    const trimmed = title.trim();
    if (!trimmed) {
      message.warning("Enter a task title");
      return;
    }
    create.mutate({
      title: trimmed,
      description: description.trim(),
      priority,
      due_date: dueDate || null,
      assignee: assignee.trim(),
      source_kind: defaults?.source_kind ?? "",
      source_label: defaults?.source_label ?? "",
      source_url: defaults?.source_url ?? "",
      claim_local_id: defaults?.claim_local_id ?? "",
      evidence_label: defaults?.evidence_label ?? "",
      anchor_id: defaults?.anchor_id ?? null,
      draft_id: defaults?.draft_id ?? null,
      comment_id: defaults?.comment_id ?? null,
      correspondence_label: defaults?.correspondence_label ?? "",
    });
  };

  const sourceBadge = displaySourceBadge(defaults);

  return (
    <Modal
      title={sourceBadge ? "Turn into task" : "New task"}
      open={open}
      onCancel={onClose}
      onOk={handleSubmit}
      okText="Create task"
      confirmLoading={create.isPending}
      destroyOnHidden
      width={480}
    >
      <div className="task-modal-form">
        {sourceBadge && (
          <div className="task-modal-source">
            <LinkOutlined />
            <span>Linked source:</span>
            <span className="task-source-chip">{sourceBadge}</span>
          </div>
        )}

        <label className="task-field">
          <span className="task-field-label">Title</span>
          <Input
            autoFocus
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            onPressEnter={handleSubmit}
            placeholder="What needs to be done?"
            maxLength={300}
          />
        </label>

        <div className="task-field-row">
          <label className="task-field">
            <span className="task-field-label">Priority</span>
            <Select
              size="small"
              value={priority}
              onChange={(v) => setPriority(v)}
              options={PRIORITY_OPTIONS}
              style={{ width: "100%" }}
            />
          </label>

          <label className="task-field">
            <span className="task-field-label">Due date</span>
            <input
              type="date"
              className="task-date-input"
              value={dueDate}
              onChange={(e) => setDueDate(e.target.value)}
            />
          </label>

          <label className="task-field">
            <span className="task-field-label">Assignee</span>
            <Input
              size="small"
              value={assignee}
              onChange={(e) => setAssignee(e.target.value)}
              placeholder="Me, Counsel…"
              maxLength={120}
            />
          </label>
        </div>

        <label className="task-field">
          <span className="task-field-label">Description</span>
          <Input.TextArea
            rows={4}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Context, next steps, or pinpoint notes…"
          />
        </label>
      </div>
    </Modal>
  );
}
