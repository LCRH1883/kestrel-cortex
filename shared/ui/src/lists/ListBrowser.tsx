import { ListScope, useListSetting } from "./useListSetting";
import { Empty, Input, Modal, Select, Space } from "antd";
import { useContext, useEffect, useImperativeHandle, type Ref, useRef, useState } from "react";
import { displayedLists, type DisplayList, type DisplayRow } from "./displayedLists";
import { type Fields } from "./order";
import { useListTools } from "./useListTools";

function Results({ list, jump }: { list: DisplayList; jump: (row: DisplayRow) => void }) {
  const [query, setQuery] = useListSetting("displayed-query", "");
  const fields: Fields<DisplayRow> = { Text: r => r.text, Position: r => r.position };
  if (!list.columns.includes("Date") && list.rows.some(r => r.date)) fields.Date = r => r.date;
  list.columns.forEach((name, index) => {
    if (name) fields[Object.hasOwn(fields, name) ? `${name} (column ${index + 1})` : name] = r => r.cells[index];
  });
  const q = query.trim().toLocaleLowerCase();
  const tools = useListTools(list.rows.filter(row => row.text.toLocaleLowerCase().includes(q)), fields, "displayed rows");
  return <>
    <div style={{ display: "flex", gap: 8, marginBlock: 12, alignItems: "center" }}>
      <Input size="small" placeholder="Filter displayed rows" aria-label="Filter displayed rows" allowClear
        value={query} onChange={event => setQuery(event.target.value)} />
      {tools.controls}
    </div>
    <div className="muted" aria-live="polite">{tools.rows.length} of {list.rows.length} displayed rows. Select a row to locate it in the original list.</div>
    <div style={{ maxHeight: "48vh", overflow: "auto", marginTop: 8 }}>
      {tools.rows.map(row => (
        <button className="lr" key={row.position} type="button" onClick={() => jump(row)}>
          <span className="lr-line" style={{ alignItems: "baseline" }}>
            <span className="muted num">{row.position}</span>
            <span style={{ whiteSpace: "normal", textAlign: "left", overflowWrap: "anywhere" }}>{row.text}</span>
          </span>
        </button>
      ))}
    </div>
  </>;
}

/** Read the screen only on request. Release the snapshot on close and navigation. */
export function ListBrowser({ showRef }: { showRef: Ref<() => void> }) {
  const scope = useContext(ListScope);
  const [lists, setLists] = useState<DisplayList[]>();
  const [index, setIndex] = useState(0);
  const target = useRef<HTMLElement | null>(null);
  function show() {
    const dialog = Array.from(document.querySelectorAll<HTMLElement>('[role="dialog"]')).filter(el => el.getClientRects().length).at(-1);
    const found = displayedLists(dialog ?? document);
    const focused = found.findIndex(list => list.rows.some(r => r.element.contains(document.activeElement)));
    setIndex(Math.max(0, focused));
    setLists(found);
  }
  useImperativeHandle(showRef, () => show, []);
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (lists || !(event.ctrlKey || event.metaKey) || !event.shiftKey || event.key.toLowerCase() !== "l") return;
      event.preventDefault();
      show();
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [lists]);
  function locate() {
    const el = target.current;
    target.current = null;
    if (!el?.isConnected) return;
    const focus = el.matches("button,a,[tabindex]") ? el : el.querySelector<HTMLElement>("button,a,[tabindex]");
    focus?.focus({ preventScroll: true });
    el.scrollIntoView({ block: "center", inline: "nearest" });
    el.animate([{ outline: "2px solid currentColor" }, { outline: "2px solid transparent" }], 1800);
  }
  return (
    <Modal open={!!lists} width={720} title="Lists on this screen" footer={null}
      onCancel={() => setLists(undefined)} afterClose={locate} destroyOnHidden>
      {lists && (lists.length ? <Space orientation="vertical" style={{ width: "100%" }}>
        <Select aria-label="Choose a list" style={{ width: "100%" }} value={index} onChange={setIndex}
          options={lists.map((l, i) => ({ value: i, label: `${l.name} (${l.rows.length})` }))} />
        <ListScope.Provider value={scope + "/" + lists[index].preferenceId}>
          <Results key={index} list={lists[index]} jump={row => { target.current = row.element; setLists(undefined); }} />
        </ListScope.Provider>
      </Space> : <Empty description="No displayed records. Open a list or expand a section first." />)}
    </Modal>
  );
}
