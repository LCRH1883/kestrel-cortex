import {
  BoldOutlined,
  BookOutlined,
  CheckSquareOutlined,
  HighlightOutlined,
  ItalicOutlined,
  LinkOutlined,
  MinusOutlined,
  NodeIndexOutlined,
  OrderedListOutlined,
  ScheduleOutlined,
  TableOutlined,
  UnderlineOutlined,
  UnorderedListOutlined,
} from "@caseorg/ui/icons";
import type { Editor } from "@tiptap/react";
import { Button, Divider, Tooltip } from "antd";

interface Props {
  editor: Editor;
  /** Notes: only the everyday formatting buttons. */
  compact?: boolean;
  onReference: () => void;
  onCite: () => void;
  /** Left out where a block cannot be linked. */
  onLinkBlock?: () => void;
  /** Left out where there is no saved note for the task to point back to. */
  onMakeTask?: () => void;
  creatingTask: boolean;
}

/** The formatting buttons above the text. */
export function RichNoteToolbar({ editor, compact, onReference, onCite, onLinkBlock, onMakeTask, creatingTask }: Props) {
  return (
    // Pressing a button keeps the cursor in the text, so the next letter typed lands there.
    <div className="rn-toolbar" role="toolbar" aria-label="Note formatting" onMouseDown={(e) => e.preventDefault()}>
      {!compact && (<>
      <Tooltip title="Heading 1">
        <Button
          size="small"
          type={editor.isActive("heading", { level: 1 }) ? "primary" : "text"}
          onClick={() => editor.chain().focus().toggleHeading({ level: 1 }).run()}
          aria-label="Heading 1"
        >
          H1
        </Button>
      </Tooltip>
      </>)}
      <Tooltip title={compact ? "Heading" : "Heading 2"}>
        <Button
          size="small"
          type={editor.isActive("heading", { level: 2 }) ? "primary" : "text"}
          onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}
          aria-label={compact ? "Heading" : "Heading 2"}
        >
          {compact ? "H" : "H2"}
        </Button>
      </Tooltip>
      {!compact && (<>
      <Tooltip title="Heading 3">
        <Button
          size="small"
          type={editor.isActive("heading", { level: 3 }) ? "primary" : "text"}
          onClick={() => editor.chain().focus().toggleHeading({ level: 3 }).run()}
          aria-label="Heading 3"
        >
          H3
        </Button>
      </Tooltip>
      </>)}
      <Divider orientation="vertical" />

      <Tooltip title="Bold">
        <Button
          size="small"
          type={editor.isActive("bold") ? "primary" : "text"}
          icon={<BoldOutlined />}
          onClick={() => editor.chain().focus().toggleBold().run()}
          aria-label="Bold"
        />
      </Tooltip>
      <Tooltip title="Italic">
        <Button
          size="small"
          type={editor.isActive("italic") ? "primary" : "text"}
          icon={<ItalicOutlined />}
          onClick={() => editor.chain().focus().toggleItalic().run()}
          aria-label="Italic"
        />
      </Tooltip>
      {!compact && (<>
      <Tooltip title="Underline">
        <Button
          size="small"
          type={editor.isActive("underline") ? "primary" : "text"}
          icon={<UnderlineOutlined />}
          onClick={() => editor.chain().focus().toggleUnderline().run()}
          aria-label="Underline"
        />
      </Tooltip>
      </>)}
      <Tooltip title="Highlight">
        <Button
          size="small"
          type={editor.isActive("highlight") ? "primary" : "text"}
          icon={<HighlightOutlined />}
          onClick={() => editor.chain().focus().toggleHighlight().run()}
          aria-label="Highlight"
        />
      </Tooltip>

      <Divider orientation="vertical" />

      <Tooltip title="Bullet list">
        <Button
          size="small"
          type={editor.isActive("bulletList") ? "primary" : "text"}
          icon={<UnorderedListOutlined />}
          onClick={() => editor.chain().focus().toggleBulletList().run()}
          aria-label="Bullet list"
        />
      </Tooltip>
      <Tooltip title="Numbered list">
        <Button
          size="small"
          type={editor.isActive("orderedList") ? "primary" : "text"}
          icon={<OrderedListOutlined />}
          onClick={() => editor.chain().focus().toggleOrderedList().run()}
          aria-label="Numbered list"
        />
      </Tooltip>
      <Tooltip title="Checklist">
        <Button
          size="small"
          type={editor.isActive("taskList") ? "primary" : "text"}
          icon={<CheckSquareOutlined />}
          onClick={() => editor.chain().focus().toggleTaskList().run()}
          aria-label="Checklist"
        />
      </Tooltip>
      {!compact && (<>
      <Tooltip title="Quote block">
        <Button
          size="small"
          type={editor.isActive("blockquote") ? "primary" : "text"}
          onClick={() => editor.chain().focus().toggleBlockquote().run()}
          aria-label="Quote block"
        >
          “”
        </Button>
      </Tooltip>
      <Tooltip title="Insert 3×3 table">
        <Button
          size="small"
          type={editor.isActive("table") ? "primary" : "text"}
          icon={<TableOutlined />}
          onClick={() => editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()}
          aria-label="Insert table"
        />
      </Tooltip>
      <Tooltip title="Divider">
        <Button
          size="small"
          type="text"
          icon={<MinusOutlined />}
          onClick={() => editor.chain().focus().setHorizontalRule().run()}
          aria-label="Divider"
        />
      </Tooltip>
      <Divider orientation="vertical" />

      <Tooltip title="Insert clickable case reference (or type [[)">
        <Button
          size="small"
          type="text"
          icon={<LinkOutlined />}
          onClick={onReference}
          aria-label="Insert reference"
        >
          Ref
        </Button>
      </Tooltip>
      <Tooltip title="Insert a citation to a saved case or legislation (/cite, Ctrl/⌘+Shift+C)">
        <Button
          size="small"
          type="text"
          icon={<BookOutlined />}
          onMouseDown={(e) => e.preventDefault()}
          onClick={onCite}
          aria-label="Insert citation"
        >
          Cite
        </Button>
      </Tooltip>
      {onLinkBlock && (
      <Tooltip title="Link current block to a Claim, Evidence, Correspondence, or Authority">
        <Button
          size="small"
          type="text"
          icon={<NodeIndexOutlined />}
          onClick={onLinkBlock}
          aria-label="Link block to case item"
        >
          Link block
        </Button>
      </Tooltip>
      )}
      {onMakeTask && (
      <Tooltip title="Turn current block into a Task">
        <Button
          size="small"
          type="text"
          icon={<ScheduleOutlined />}
          loading={creatingTask}
          onClick={onMakeTask}
          aria-label="Turn block into task"
        >
          Task
        </Button>
      </Tooltip>
      )}
      </>)}
      {/* Print and Export PDF are in the note's ⋯ menu (DraftEditor), with the other less frequent actions. */}
    </div>
  );
}
