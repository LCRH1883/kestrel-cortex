import { CheckSquareOutlined, CommentOutlined, CopyOutlined, FileTextOutlined, FileWordOutlined, LinkOutlined } from "@caseorg/ui/icons";
import { Button, Dropdown, Tooltip } from "antd";
import type { ReactNode } from "react";
import type { SelectionAction } from "./PdfReader";

/** The buttons for a selected passage, beside it on the page (short words) and under the page. */
export function PassageActions({ compact, disabled, busy, own, onOwn, onMore, onLink, onComment, onNote, onTask, onWord, onCopy, tools }: {
  compact: boolean;
  disabled: boolean;
  busy: string | null;
  /** The screen's own action, shown first. */
  own?: SelectionAction;
  onOwn: () => void;
  /** One of the screen's further uses of the selected text was chosen. */
  onMore?: (key: string) => void;
  onLink: () => void;
  onComment: () => void;
  onNote: () => void;
  onTask: () => void;
  onWord: () => void;
  onCopy: () => void;
  tools?: ReactNode;
}) {
  return (
    <>
      {own && (
        <Button
          size="small"
          type="primary"
          icon={own.icon}
          data-selection-action=""
          onClick={onOwn}
          loading={busy === "custom"}
          disabled={disabled}
        >
          {own.label}
        </Button>
      )}
      {own?.more && (
        <Dropdown
          trigger={["click"]}
          disabled={disabled}
          menu={{ items: own.more.items.map((it) => ({ key: it.key, label: it.label })), onClick: ({ key }) => onMore?.(key) }}
        >
          <Button size="small" aria-haspopup="menu">{own.more.label}</Button>
        </Dropdown>
      )}
      <Button
        size="small"
        type={own ? "default" : "primary"}
        icon={<LinkOutlined />}
        onClick={onLink}
        disabled={disabled}
      >
        Link to claim
      </Button>
      {tools}
      <Button
        size="small"
        icon={<CommentOutlined />}
        aria-label="Comment on passage"
        onClick={onComment}
        disabled={disabled}
      >
        Comment
      </Button>
      <Button
        size="small"
        icon={<FileTextOutlined />}
        aria-label="Extract to note"
        onClick={onNote}
        loading={busy === "extract"}
        disabled={disabled}
      >
        {compact ? "Note" : "Extract to note"}
      </Button>
      <Button
        size="small"
        icon={<CheckSquareOutlined />}
        aria-label="Turn into task"
        onClick={onTask}
        loading={busy === "task"}
        disabled={disabled}
      >
        {compact ? "Task" : "Turn into task"}
      </Button>
      <Tooltip title="Extract to a Word (.docx) note">
        <Button
          size="small"
          icon={<FileWordOutlined />}
          aria-label="Extract to Word"
          onClick={onWord}
          loading={busy === "extract-docx"}
          disabled={disabled}
        >
          Word
        </Button>
      </Tooltip>
      <Button
        size="small"
        icon={<CopyOutlined />}
        aria-label="Copy citation"
        onClick={onCopy}
        loading={busy === "copy"}
        disabled={disabled}
      >
        {compact ? "Copy" : "Copy citation"}
      </Button>
    </>
  );
}
