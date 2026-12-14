import {
  CheckCircleOutlined,
  CheckSquareOutlined,
  DeleteOutlined,
  EditOutlined,
  FileTextOutlined,
  RedoOutlined,
} from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Input, Popconfirm, Select, Skeleton, Space, Tag, Tooltip } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, ApiError, apiUrl } from "@caseorg/api-client/api";
import {
  COMMENT_CATEGORIES,
  type CommentCategory,
  type SourceComment,
} from "@caseorg/viewers/pdf/PdfReader";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { shortDate } from "../evidence/kinds";
import { commentMenuItems } from "./readerMenus";
import "./reader.css";

export interface CommentsPanelProps {
  code: string;
  label: string;
  version: number;
  comments: SourceComment[];
  loading?: boolean;
  selectedCommentId?: number;
  onJumpToComment: (comment: SourceComment) => void;
}

const CATEGORY_COLOR: Record<CommentCategory, string> = {
  note: "gold",
  question: "blue",
  issue: "volcano",
  followup: "cyan",
};

function pageBadge(c: SourceComment): string | null {
  const { page_start, page_end } = c.anchor;
  if (!page_start) return c.anchor.locator_label || null;
  return page_end && page_end !== page_start ? `pp. ${page_start}–${page_end}` : `p. ${page_start}`;
}

export function CommentsPanel({
  code,
  label,
  version,
  comments,
  loading,
  selectedCommentId,
  onJumpToComment,
}: CommentsPanelProps) {
  const { message, modal } = AntApp.useApp();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editBody, setEditBody] = useState("");
  const [editCategory, setEditCategory] = useState<CommentCategory>("note");
  const [savingNoteId, setSavingNoteId] = useState<number | null>(null);
  const [creatingTaskId, setCreatingTaskId] = useState<number | null>(null);
  const [showResolved, setShowResolved] = useState(true);
  const cardRefs = useRef(new Map<number, HTMLDivElement | null>());

  useEffect(() => {
    if (!selectedCommentId) return;
    const el = cardRefs.current.get(selectedCommentId);
    if (el) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [selectedCommentId]);

  const invalidate = () => qc.invalidateQueries({ queryKey: ["comments", code, label, version] });

  const patchComment = useMutation({
    mutationFn: ({
      id,
      patch,
    }: {
      id: number;
      patch: { body?: string; category?: CommentCategory; resolved?: boolean };
    }) =>
      api<SourceComment>(`proceedings/${code}/comments/${id}`, {
        method: "PATCH",
        body: JSON.stringify(patch),
      }),
    onSuccess: () => {
      invalidate();
      setEditingId(null);
    },
    onError: (e: Error) => message.error(e.message),
  });

  const removeComment = useMutation({
    mutationFn: async (id: number) => {
      const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
      const token = m ? decodeURIComponent(m[1]) : "";
      const res = await fetch(apiUrl(`proceedings/${code}/comments/${id}`), {
        method: "DELETE",
        credentials: "same-origin",
        headers: { "X-CSRFToken": token },
      });
      if (!res.ok) throw new ApiError(res.status, res.statusText);
    },
    onSuccess: () => {
      invalidate();
      message.success("Comment deleted");
    },
    onError: (e: Error) => message.error(e.message),
  });

  async function saveAsNote(c: SourceComment) {
    setSavingNoteId(c.id);
    try {
      const res = await api<{ comment: SourceComment; draft_id: number; draft_title: string; url: string }>(
        `proceedings/${code}/comments/${c.id}/save-as-note`,
        { method: "POST", body: JSON.stringify({}) },
      );
      invalidate();
      message.success(
        <span>
          Saved as note:{" "}
          <a
            href={res.url}
            onClick={(e) => {
              e.preventDefault();
              navigate(res.url);
            }}
          >
            {res.draft_title}
          </a>
        </span>,
      );
    } catch (e) {
      message.error((e as Error).message);
    } finally {
      setSavingNoteId(null);
    }
  }

  async function turnIntoTask(c: SourceComment) {
    setCreatingTaskId(c.id);
    try {
      const pg = pageBadge(c);
      const shortBody = c.body.length > 80 ? `${c.body.slice(0, 77)}…` : c.body;
      const quotePart = c.anchor.quote ? `\n\nQuoted passage (${label}${pg ? `, ${pg}` : ""}):\n“${c.anchor.quote}”` : "";
      await api(`proceedings/${code}/tasks`, {
        method: "POST",
        body: JSON.stringify({
          title: `${c.category_label}: ${shortBody}`,
          description: `${c.body}${quotePart}`,
          evidence_label: label,
          anchor_id: c.anchor_id,
          comment_id: c.id,
        }),
      });
      message.success(
        <span>
          Task created.{" "}
          <a
            href={`/c/${code}/tasks`}
            onClick={(e) => {
              e.preventDefault();
              navigate(`/c/${code}/tasks`);
            }}
          >
            Open tasks
          </a>
        </span>,
      );
    } catch (e) {
      const unavailable =
        e instanceof ApiError && (e.status === 501 || (e.status === 404 && e.message === "Not Found"));
      if (unavailable) message.info("Tasks are not available yet");
      else message.error((e as Error).message);
    } finally {
      setCreatingTaskId(null);
    }
  }

  function startEdit(c: SourceComment) {
    setEditingId(c.id);
    setEditBody(c.body);
    setEditCategory(c.category);
  }

  if (loading) return <Skeleton active style={{ padding: 12 }} />;

  if (!comments.length) {
    return (
      <div className="empty-line">
        No comments on this document yet. Select text on a page and click <b>Comment</b> to add one.
      </div>
    );
  }

  const resolvedCount = comments.filter((c) => c.resolved).length;
  const visible = showResolved ? comments : comments.filter((c) => !c.resolved);

  return (
    <div className="cm-list">
      {resolvedCount > 0 && (
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 12 }}>
          <span className="muted">
            {comments.length - resolvedCount} open · {resolvedCount} resolved
          </span>
          <Button size="small" type="link" style={{ padding: 0 }} onClick={() => setShowResolved((v) => !v)}>
            {showResolved ? "Hide resolved" : "Show resolved"}
          </Button>
        </div>
      )}

      {visible.map((c) => {
        const isEditing = editingId === c.id;
        const isSelected = selectedCommentId === c.id;
        const badge = pageBadge(c);
        const menu = () =>
          commentMenuItems(c, {
            message,
            navigate,
            jump: () => onJumpToComment(c),
            edit: () => startEdit(c),
            setResolved: (resolved) => patchComment.mutate({ id: c.id, patch: { resolved } }),
            saveAsNote: () => saveAsNote(c),
            turnIntoTask: () => turnIntoTask(c),
            confirmDelete: () =>
              modal.confirm({
                title: "Delete this comment?",
                okText: "Delete",
                okButtonProps: { danger: true },
                onOk: () => removeComment.mutate(c.id),
              }),
          });
        return (
          <ContextMenu key={c.id} items={menu} label={`Actions for comment${badge ? ` on ${badge}` : ""}`}>
            <div
              ref={(el) => {
                cardRefs.current.set(c.id, el);
              }}
              className={`cm-item${c.resolved ? " cm-item--resolved" : ""}`}
              aria-current={isSelected ? "true" : undefined}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                {badge && (
                  <Button
                    size="small"
                    className="mono"
                    style={{ height: 22, padding: "0 6px", fontSize: 12 }}
                    onClick={() => onJumpToComment(c)}
                  >
                    {badge}
                  </Button>
                )}
                <Tag color={CATEGORY_COLOR[c.category] ?? "default"} className="cm-cat" style={{ marginInlineEnd: 0 }}>
                  {c.category_label}
                </Tag>
                {c.resolved && (
                  <span className="cm-resolved">
                    <span className="dot m-ok" aria-hidden />
                    Resolved
                  </span>
                )}
                <span style={{ flex: 1 }} />
                <span className="muted num" style={{ fontSize: 12 }}>
                  {shortDate(c.created_at)}
                </span>
              </div>

              {(c.anchor.quote || c.anchor.description) && (
                <div
                  className="quote"
                  role="button"
                  tabIndex={0}
                  onClick={() => onJumpToComment(c)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onJumpToComment(c);
                    }
                  }}
                  style={{
                    cursor: "pointer",
                    fontSize: 12,
                    lineHeight: "17px",
                    maxHeight: 68,
                    overflow: "hidden",
                  }}
                  title="Jump to passage"
                >
                  “{c.anchor.quote || c.anchor.description}”
                </div>
              )}

              {isEditing ? (
                <div style={{ display: "grid", gap: 6 }}>
                  <Select
                    size="small"
                    aria-label="Category"
                    value={editCategory}
                    onChange={setEditCategory}
                    options={COMMENT_CATEGORIES.map((cat) => ({ value: cat.value, label: cat.label }))}
                  />
                  <Input.TextArea
                    aria-label="Edit comment"
                    autoSize={{ minRows: 2, maxRows: 6 }}
                    value={editBody}
                    onChange={(e) => setEditBody(e.target.value)}
                  />
                  <div style={{ display: "flex", justifyContent: "flex-end", gap: 4 }}>
                    <Button size="small" onClick={() => setEditingId(null)}>
                      Cancel
                    </Button>
                    <Button
                      size="small"
                      type="primary"
                      disabled={!editBody.trim()}
                      loading={patchComment.isPending}
                      onClick={() =>
                        patchComment.mutate({ id: c.id, patch: { body: editBody.trim(), category: editCategory } })
                      }
                    >
                      Save
                    </Button>
                  </div>
                </div>
              ) : (
                <div style={{ fontSize: 13, whiteSpace: "pre-wrap", wordBreak: "break-word" }}>{c.body}</div>
              )}

              {!isEditing && (
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    flexWrap: "wrap",
                    gap: 4,
                    paddingTop: 2,
                  }}
                >
                  {c.saved_note_id && c.saved_note_url ? (
                    <Link to={c.saved_note_url} style={{ fontSize: 12, marginRight: 4 }}>
                      <FileTextOutlined /> Open note
                    </Link>
                  ) : (
                    <Button
                      size="small"
                      type="text"
                      icon={<FileTextOutlined />}
                      loading={savingNoteId === c.id}
                      onClick={() => saveAsNote(c)}
                    >
                      Save as note
                    </Button>
                  )}
                  <Button
                    size="small"
                    type="text"
                    icon={<CheckSquareOutlined />}
                    loading={creatingTaskId === c.id}
                    onClick={() => turnIntoTask(c)}
                  >
                    Turn into task
                  </Button>
                  <span style={{ flex: 1 }} />
                  <Space size={0}>
                    <Tooltip title={c.resolved ? "Reopen comment" : "Mark resolved"}>
                      <Button
                        size="small"
                        type="text"
                        aria-label={c.resolved ? "Reopen comment" : "Resolve comment"}
                        icon={c.resolved ? <RedoOutlined /> : <CheckCircleOutlined />}
                        onClick={() => patchComment.mutate({ id: c.id, patch: { resolved: !c.resolved } })}
                      />
                    </Tooltip>
                    <Tooltip title="Edit comment">
                      <Button
                        size="small"
                        type="text"
                        aria-label="Edit comment"
                        icon={<EditOutlined />}
                        onClick={() => startEdit(c)}
                      />
                    </Tooltip>
                    <Popconfirm
                      title="Delete this comment?"
                      okText="Delete"
                      okButtonProps={{ danger: true }}
                      onConfirm={() => removeComment.mutate(c.id)}
                    >
                      <Tooltip title="Delete comment">
                        <Button size="small" type="text" danger aria-label="Delete comment" icon={<DeleteOutlined />} />
                      </Tooltip>
                    </Popconfirm>
                  </Space>
                </div>
              )}
            </div>
          </ContextMenu>
        );
      })}
    </div>
  );
}
