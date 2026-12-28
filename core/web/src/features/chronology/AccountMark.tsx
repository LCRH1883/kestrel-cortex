import { Popover } from "antd";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { MARK_HELP, type MarkWords } from "./accountMarkWords";
import "./accountMark.css";

/** What the records say about two accounts side by side: always a mark and its words, never colour alone. */
export function AccountMark({ words, inline }: { words: MarkWords | null; inline?: boolean }) {
  if (!words) return null;
  return (
    <span className={`acc-mark${inline ? " acc-mark--inline" : ""}`}>
      <StatusChip tone={words.tone} title={words.title}>{words.label}</StatusChip>
      {words.detail && <span className="acc-mark-detail">{words.detail}</span>}
    </span>
  );
}

/** "What the marks mean": each mark with one sentence. */
export function MarkHelp() {
  return (
    <Popover trigger="click" placement="bottomRight" content={
      <dl className="acc-help">
        {MARK_HELP.map((m) => (
          <div key={m.label}>
            <dt><StatusChip tone={m.tone}>{m.label}</StatusChip></dt>
            <dd>{m.help}</dd>
          </div>
        ))}
      </dl>
    }>
      <button type="button" className="acc-help-open ref-link">What the marks mean</button>
    </Popover>
  );
}
