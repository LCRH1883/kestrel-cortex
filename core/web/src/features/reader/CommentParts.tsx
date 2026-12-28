import { passageText } from "@caseorg/viewers/pdf/cite";
import { Button, Input, Select } from "antd";
import { COMMENT_CATEGORIES, type CommentCategory, type SourceComment } from "@caseorg/viewers/pdf/PdfReader";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { shortDate } from "../evidence/kinds";

/** A comment's first lines: its kind, place, date and state, and the passage it is on. */
export function CommentHead({ comment: c, where, onJump }: { comment: SourceComment; where: string | null; onJump: () => void }) {
  const quote = passageText(c.anchor);
  return (
    <>
      <div className="cm-top">
        <span className={`cm-cat cm-cat--${c.category}`}>{c.category_label}</span>
        {where && <Button size="small" type="link" className="cm-where" title="Jump to passage" onClick={onJump}>{where}</Button>}
        {c.resolved && <StatusChip tone="ok">Resolved</StatusChip>}
        <span className="cm-by">{[c.created_by, shortDate(c.created_at)].filter(Boolean).join(", ")}</span>
      </div>
      {quote && <button type="button" className="cm-quote" title="Jump to passage" onClick={onJump}>“{quote}”</button>}
    </>
  );
}

/** Changing a comment where it stands. */
export function CommentEditor({ category, onCategory, body, onBody, saving, onSave, onCancel }: {
  category: CommentCategory;
  onCategory: (category: CommentCategory) => void;
  body: string;
  onBody: (body: string) => void;
  saving: boolean;
  onSave: () => void;
  onCancel: () => void;
}) {
  return (
    <div className="cm-edit">
      <Select size="small" aria-label="Category" value={category} onChange={onCategory}
        options={COMMENT_CATEGORIES.map((cat) => ({ value: cat.value, label: cat.label }))} />
      <Input.TextArea aria-label="Edit comment" autoSize={{ minRows: 2, maxRows: 6 }} value={body} onChange={(e) => onBody(e.target.value)} />
      <div className="row-end">
        <Button size="small" onClick={onCancel}>Cancel</Button>
        <Button size="small" type="primary" disabled={!body.trim()} loading={saving} onClick={onSave}>Save</Button>
      </div>
    </div>
  );
}
