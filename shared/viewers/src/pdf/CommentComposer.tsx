import { Button, Input, Select } from "antd";
import { COMMENT_CATEGORIES, type CommentCategory } from "./comments";

/** The form for a comment on the selected passage; the reader puts it in a window or docks it in a panel. */
export function CommentComposer({ quote, category, onCategory, body, onBody, saving, onSave, onCancel }: {
  quote?: string;
  category: CommentCategory;
  onCategory: (category: CommentCategory) => void;
  body: string;
  onBody: (body: string) => void;
  saving: boolean;
  onSave: () => void;
  onCancel: () => void;
}) {
  return (
    <div className="pdf-comment">
      {quote != null && <div className="quote pdf-dock__quote pdf-comment__quote">“{quote}”</div>}
      <div className="pdf-comment__row">
        <span className="pdf-comment__label">Category</span>
        <Select size="small" aria-label="Comment category" value={category} onChange={onCategory}
          options={COMMENT_CATEGORIES.map((c) => ({ value: c.value, label: c.label }))} />
      </div>
      <Input.TextArea aria-label="Comment text" placeholder="Add a comment on this passage…" autoSize={{ minRows: 2, maxRows: 6 }}
        value={body} onChange={(e) => onBody(e.target.value)} autoFocus />
      <div className="pdf-comment__end">
        <Button size="small" onClick={onCancel}>Cancel</Button>
        <Button size="small" type="primary" disabled={!body.trim()} loading={saving} onClick={onSave}>Save comment</Button>
      </div>
    </div>
  );
}
