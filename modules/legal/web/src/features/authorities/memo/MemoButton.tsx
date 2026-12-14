import { RobotOutlined } from "@ant-design/icons";
import { Button, Tooltip } from "antd";
import { useCallback, useEffect, useRef } from "react";
import { useSearchParams } from "react-router-dom";
import { usePanelForm } from "../../claims/ui";
import { MemoPanel } from "./MemoPanel";

/** `?memo=1` on an allegation opens the memo form in the right panel, so Back/Forward and links restore it. */
export const MEMO_PARAM = "memo";

/**
 * "Draft research memo (AI)" for the claims workbench header. The form lives in the workbench's
 * right panel; whether it is open is kept in the URL.
 */
export function MemoButton({ code, localId }: { code: string; localId: string }) {
  const panel = usePanelForm();
  const [params, setParams] = useSearchParams();
  const want = params.get(MEMO_PARAM) === "1";
  const key = `research-memo-${localId}`;

  const show = useCallback(() => {
    if (!panel) return;
    const close = () =>
      setParams((prev) => {
        const next = new URLSearchParams(prev);
        next.delete(MEMO_PARAM);
        return next;
      });
    panel.open({
      key,
      title: "Research memo (AI)",
      node: <MemoPanel key={key} code={code} localId={localId} onClose={close} />,
    });
  }, [panel, key, code, localId, setParams]);

  // Only the memo flag (and the allegation) drive the panel: other URL changes, such as opening a
  // passage in the Source tab, must not pull the panel back to this form.
  const showRef = useRef(show);
  showRef.current = show;
  useEffect(() => {
    if (!panel) return;
    if (!want) {
      panel.close(key);
      return;
    }
    // After the workbench's own effects, which clear forms when the allegation changes.
    const t = window.setTimeout(() => showRef.current());
    return () => window.clearTimeout(t);
  }, [want, panel, key]);

  // Already in the URL (e.g. another form took the panel): show it again; otherwise add it, so Back closes it.
  const open = () =>
    want
      ? show()
      : setParams((prev) => {
          const next = new URLSearchParams(prev);
          next.set(MEMO_PARAM, "1");
          return next;
        });

  return (
    <Tooltip title="An AI drafts a research memo from the authorities, sections and arguments on this allegation">
      <Button size="small" icon={<RobotOutlined />} onClick={open} aria-pressed={want}>
        Draft research memo (AI)
      </Button>
    </Tooltip>
  );
}
