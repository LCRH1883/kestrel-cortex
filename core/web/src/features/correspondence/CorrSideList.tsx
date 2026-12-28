import { PaperClipOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, type KeyboardEvent } from "react";
import { api } from "@caseorg/api-client/api";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { stepRow, type CorrRow } from "./corrRows";
import { rowDate, rowName, Way } from "./CorrTable";
import type { ConversationView } from "./types";
import type { useCorrRowMenu } from "./useCorrRowMenu";

/** Beside an open item: the rest of its thread, then the list it was opened from. ↑ ↓ open the next one by date. */
export function CorrSideList({ code, rows, open, isEmail, restTitle, allTitle, onOpen, menu }: {
  code: string;
  rows: CorrRow[];
  /** The open row's key. */
  open: string;
  isEmail: boolean;
  /** Heading of the rows outside the thread, e.g. "Other email". */
  restTitle: string;
  /** The same rows' heading when no thread is set apart. */
  allTitle: string;
  onOpen: (row: CorrRow) => void;
  menu: ReturnType<typeof useCorrRowMenu>;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const conversation = useQuery({
    queryKey: ["correspondence", code, open, "conversation"],
    queryFn: () => api<ConversationView>(`proceedings/${code}/correspondence/${open}/conversation`),
    enabled: isEmail,
  });
  const labels = new Set(isEmail ? conversation.data?.messages.map((m) => m.label) : []);
  const inThread = labels.size > 1 ? rows.filter((r) => r.kind === "message" && labels.has(r.label)) : [];
  const thread = inThread.length > 1 ? inThread.reverse() : [];
  const rest = thread.length ? rows.filter((r) => !thread.includes(r)) : rows;

  const heading = thread.length ? restTitle : allTitle;

  useEffect(() => {
    ref.current?.querySelector(`[data-key="${CSS.escape(open)}"]`)?.scrollIntoView({ block: "nearest" });
  }, [open, thread.length]);

  function onKeyDown(e: KeyboardEvent) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp" || !rows.length) return;
    e.preventDefault();
    const next = rows[stepRow(rows, rows.findIndex((r) => r.key === open), e.key === "ArrowDown" ? 1 : -1)] ?? rows[0];
    onOpen(next);
    ref.current?.querySelector<HTMLElement>(`[data-key="${CSS.escape(next.key)}"]`)?.focus();
  }

  const row = (r: CorrRow) => (
    <div role="listitem" key={r.key} {...menu.rowProps(r)}>
      <ListRow
        data-key={r.key}
        selected={r.key === open}
        tabIndex={r.key === open ? 0 : -1}
        onClick={() => onOpen(r)}
        aria-label={rowName(r)}
        title={<><Way row={r} word={false} /> {r.who}</>}
        meta={<span className="num">{rowDate(r)}</span>}
        secondary={
          <>
            <span className="corr-cut corr-side-subject">{r.subject}</span>
            {r.kind === "attached" && <PaperClipOutlined aria-label={`Attached to ${r.email.label}`} />}
            {r.label && <span className="mono">{r.label}</span>}
          </>
        }
      />
    </div>
  );
  return (
    <div ref={ref} onKeyDown={onKeyDown}>
      {menu.menu}
      {thread.length > 0 && (
        <PanelSection title="This thread" count={thread.length}>
          <div className="corr-list" role="list" aria-label="This thread, ↑↓ to move">{thread.map(row)}</div>
        </PanelSection>
      )}
      {rest.length > 0 && (
        <PanelSection title={heading} count={rest.length}>
          <div className="corr-list" role="list" aria-label={`${heading}, ↑↓ to move`}>{rest.map(row)}</div>
        </PanelSection>
      )}
    </div>
  );
}
