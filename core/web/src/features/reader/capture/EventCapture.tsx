import { App as AntApp } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { Anchor } from "@caseorg/viewers/pdf/types";
import { PassageToolsContext, usePassageTools, type PassageToolRequest, type PassageTools } from "@caseorg/viewers/source/passageTools";
import type { PanelTab } from "@caseorg/ui/shell/Workspace";
import { EventCapturePanel } from "./EventCapturePanel";

export type CaptureMode = "new" | "existing";

export interface CaptureState {
  mode: CaptureMode;
  passages: Anchor[];
  /** The claim the reader was opened for (?claim=), offered first. */
  claim?: string;
  /** Bumped each time a passage arrives, so the right panel opens. */
  revision: number;
}

/** The passage tools that open in the reader's right panel instead of a dialog. */
const CAPTURED = new Set(["event", "existing"]);

/**
 * The reader's New event / Add to existing event form, kept in the right panel so the document stays readable.
 * While the form is open, each further selection sent to it becomes one more passage (one more account).
 */
export function useEventCapture(code: string, onOpen: () => void) {
  const { message } = AntApp.useApp();
  const [state, setState] = useState<CaptureState | null>(null);
  const open = useRef(onOpen);
  open.current = onOpen;
  const latest = useRef(state);
  latest.current = state;

  const receive = useCallback((request: PassageToolRequest) => {
    const mode: CaptureMode = request.tool === "existing" ? "existing" : "new";
    request.resolve().then(
      (anchor) => {
        const before = latest.current;
        if (before && !before.passages.some((p) => p.id === anchor.id)) {
          message.success(`Passage ${before.passages.length + 1} added to the form`);
        }
        setState((s) => {
          if (s && s.passages.some((p) => p.id === anchor.id)) return { ...s, revision: s.revision + 1 };
          if (s) return { ...s, passages: [...s.passages, anchor], revision: s.revision + 1 };
          return { mode, passages: [anchor], claim: request.defaultClaim, revision: 1 };
        });
        open.current();
      },
      (e: Error) => message.error(`Could not use this passage: ${e.message}`),
    );
  }, [message]);

  const close = useCallback(() => setState(null), []);
  const removePassage = useCallback((id: number) => setState((s) => {
    if (!s) return s;
    const passages = s.passages.filter((p) => p.id !== id);
    return passages.length ? { ...s, passages } : null;
  }), []);
  const setMode = useCallback((mode: CaptureMode) => setState((s) => (s ? { ...s, mode } : s)), []);

  const tab: PanelTab | null = state && {
    key: "event",
    label: state.mode === "new" ? "New event" : "Add to event",
    children: (
      <EventCapturePanel code={code} state={state} onClose={close} onRemovePassage={removePassage} onMode={setMode} />
    ),
  };
  return { state, receive, tab, active: !!state };
}

/**
 * Around the viewer: New event and Add to existing event go to the capture form; every other passage tool
 * keeps its dialog. While the form is open, New event reads "Add to this event".
 */
export function CapturePassageTools({ capture, children }: {
  capture: { receive: (r: PassageToolRequest) => void; active: boolean; state: CaptureState | null };
  children: ReactNode;
}) {
  const parent = usePassageTools();
  const receive = useRef(capture.receive);
  receive.current = capture.receive;
  const Dialog = useMemo(() => {
    if (!parent) return null;
    const Inner = parent.Dialog;
    return function CaptureDialog({ request, onClose }: { request: PassageToolRequest; onClose: () => void }) {
      const captured = CAPTURED.has(request.tool);
      const sent = useRef(false);
      useEffect(() => {
        if (!captured || sent.current) return;
        sent.current = true;
        receive.current(request);
        onClose();
      }, [captured, request, onClose]);
      return captured ? null : <Inner request={request} onClose={onClose} />;
    };
  }, [parent]);
  const adding = capture.active;
  const value = useMemo<PassageTools | null>(() => parent && Dialog && {
    Dialog,
    items: parent.items.map((item) =>
      item.key === "event" && adding ? { ...item, label: "Add to this event" } : item,
    ).filter((item) => !(adding && item.key === "existing")),
  }, [parent, Dialog, adding]);
  if (!value) return <>{children}</>;
  return <PassageToolsContext.Provider value={value}>{children}</PassageToolsContext.Provider>;
}
