import { lazy, Suspense, useCallback, useMemo, useRef, useState, type ReactNode } from "react";
import { App } from "antd";
import { useLocation } from "react-router-dom";
import { NoteWindowContext, type NoteWindowApi } from "@caseorg/ui/notes/noteWindow";
import type { NotePadHandle } from "./NotePad";
import type { NoteTarget } from "./NoteWindow";

const NoteWindow = lazy(() => import("./NoteWindow").then((m) => ({ default: m.NoteWindow })));

/** Holds the one note window, above every screen, so it stays open while you move around the app. */
export function NoteWindowProvider({ children }: { children: ReactNode }) {
  const { message } = App.useApp();
  const [target, setTarget] = useState<NoteTarget | null>(null);
  const pad = useRef<NotePadHandle>(null);
  const seq = useRef(0);
  const opener = useRef<HTMLElement | null>(null);
  const { pathname, search } = useLocation();
  const here = useRef("");
  here.current = pathname + search;

  /** Show another note, once what is typed in the open one is saved. */
  const show = useCallback(async (next: Omit<NoteTarget, "seq">) => {
    if (document.activeElement instanceof HTMLElement && !document.activeElement.closest(".float")) opener.current = document.activeElement;
    if (!(await (pad.current?.settle() ?? true))) {
      message.warning("The open note is not saved yet. Try again in a moment.");
      return;
    }
    setTarget({ ...next, seq: ++seq.current });
  }, [message]);

  const api = useMemo<NoteWindowApi>(() => ({
    newNote: ({ code, source }) => void show({ code, source, path: source ? undefined : here.current }),
    openNote: (code, id) => void show({ code, id }),
  }), [show]);

  function close() {
    setTarget(null);
    if (opener.current?.isConnected) opener.current.focus({ preventScroll: true });
  }
  return (
    <NoteWindowContext.Provider value={api}>
      {children}
      {target && (
        <Suspense fallback={null}>
          <NoteWindow target={target} pad={pad} onClose={close} onOpen={(id) => api.openNote(target.code, id)}
            onNew={() => api.newNote({ code: target.code })} />
        </Suspense>
      )}
    </NoteWindowContext.Provider>
  );
}
