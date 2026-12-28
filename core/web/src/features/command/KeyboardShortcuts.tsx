import { Modal } from "antd";
import { useEffect, useState } from "react";
import { asksForShortcuts, shortcutGroups } from "./shortcuts";

const MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

function typing(el: Element | null) {
  if (!(el instanceof HTMLElement)) return false;
  return el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName);
}

/** "Keyboard shortcuts" help: press ? anywhere (not while typing). */
export function KeyboardShortcuts() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!asksForShortcuts(e, typing(document.activeElement))) return;
      e.preventDefault();
      setOpen(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <Modal open={open} onCancel={() => setOpen(false)} footer={null} title="Keyboard shortcuts" width={520}>
      {shortcutGroups(MAC).map((g) => (
        <section key={g.title} className="shortcuts-group">
          <h4 style={{ margin: "12px 0 4px", fontSize: 12, fontWeight: 600 }}>{g.title}</h4>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <tbody>
              {g.items.map((s) => (
                <tr key={s.keys}>
                  <td style={{ width: 150, padding: "3px 0", verticalAlign: "top" }}><kbd>{s.keys}</kbd></td>
                  <td style={{ padding: "3px 0" }}>{s.what}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
    </Modal>
  );
}
