import { Button } from "antd";
import { Fragment, useEffect, useRef } from "react";
import { DECISIONS, decisionsFor, inboxKey } from "./inboxQueues";
import "./inboxForms.css";
import "./inboxRows.css";
import type { IntakeStatus } from "./types";

/** The other decisions for the open item or the ticked items, beside filing it in a case. Each has a key. */
export function InboxDecisions({ status, pending, onDecide }: {
  /** The open item's status; undefined for several ticked items. */
  status?: IntakeStatus;
  pending?: IntakeStatus;
  onDecide: (s: IntakeStatus) => void;
}) {
  return (
    <div className="inbox-decide-buttons">
      {decisionsFor(status).map((d) => (
        <Button key={d.key} title={`${d.label} (${d.key.toUpperCase()})`} aria-keyshortcuts={d.key} loading={pending === d.status}
          onClick={() => onDecide(d.status)}>{d.label}</Button>
      ))}
    </div>
  );
}

/** The keys that work on the list and the open item. */
export function InboxKeys() {
  const keys: [string[], string][] = [[["J", "K"], "Move"], ...DECISIONS.map((d): [string[], string] => [[d.key.toUpperCase()], d.status === "unreviewed" ? "To sort" : d.label])];
  return (
    <div className="inbox-keys">
      {keys.map(([list, does]) => <Fragment key={does}>{list.map((k) => <kbd key={k} className="inbox-key">{k}</kbd>)}<span>{does}</span></Fragment>)}
    </div>
  );
}

/** True while focus is somewhere keys mean text, or inside a dialog or menu. */
function typingIn(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el?.closest) return false;
  return Boolean(
    el.closest("input, textarea, select, [contenteditable='true'], .ant-select, .ant-modal, .ant-dropdown, .ant-popover"),
  );
}

/**
 * Inbox keys on the whole page: J/K (and ↓/↑) move through the list, S/N/U decide on the open or ticked items.
 * Off while typing or while a dialog is open.
 */
export function useInboxKeys(
  enabled: boolean,
  handlers: { move: (step: 1 | -1) => void; decide: (s: IntakeStatus) => void },
) {
  const ref = useRef(handlers);
  ref.current = handlers;
  useEffect(() => {
    if (!enabled) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented) return;
      const action = inboxKey(e, typingIn(e.target) || !!document.querySelector(".ant-modal-wrap:not([style*='none'])"));
      if (!action) return;
      e.preventDefault();
      if (action.kind === "move") ref.current.move(action.step);
      else ref.current.decide(action.status);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [enabled]);
}
