import { DownOutlined, PlusOutlined, RightOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow } from "@caseorg/ui/shell/parts";
import { EditionState, leaves } from "./binderParts";
import type { BinderRow, EditionSummary } from "./types";

/** Binder → editions, two levels. ↑/↓ move between rows. */
export function BinderTree({
  rows,
  selected,
  onSelect,
  binderMenu,
  editionMenu,
  onBuildFirst,
  building,
}: {
  rows: BinderRow[];
  selected: number | null;
  onSelect: (id: number) => void;
  binderMenu: (b: BinderRow) => ContextMenuItem[];
  editionMenu: (e: EditionSummary, b: BinderRow) => ContextMenuItem[];
  /** Create edition 1 of a binder that has none. */
  onBuildFirst: (binderId: number) => void;
  /** Binder whose first edition is being built. */
  building: number | null;
}) {
  const [closed, setClosed] = useState<Record<number, boolean>>({});
  const ref = useRef<HTMLUListElement>(null);
  const rowMenu = useContextMenuAt();
  const selectedBinder = rows.find(b => b.editions.some(e => e.id === selected))?.id;
  useEffect(() => {
    if (selectedBinder != null) {
      setClosed(c => c[selectedBinder] ? { ...c, [selectedBinder]: false } : c);
    }
  }, [selectedBinder, selected]);
  if (!rows.length) return <p className="muted u4-pad">No binders yet.</p>;

  function onKey(e: KeyboardEvent<HTMLUListElement>) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const items = Array.from(ref.current?.querySelectorAll<HTMLButtonElement>("button.u4-tree-item") ?? []);
    const at = items.findIndex((b) => b === document.activeElement);
    if (at < 0) return;
    e.preventDefault();
    items[Math.min(items.length - 1, Math.max(0, at + (e.key === "ArrowDown" ? 1 : -1)))].focus();
  }

  return (
    <>
      <ul className="u4-plain u4-tree" ref={ref} onKeyDown={onKey} aria-label="Binders and editions">
        {rows.map((b) => {
          const open = !closed[b.id];
          return (
            <li key={b.id}>
              <button
                type="button"
                className="u4-tree-item u4-tree-binder"
                aria-expanded={open}
                onClick={() => setClosed((c) => ({ ...c, [b.id]: open }))}
                title={b.purpose || undefined}
                {...rowMenu.bind(() => binderMenu(b))}
              >
                {open ? <DownOutlined aria-hidden /> : <RightOutlined aria-hidden />}
                <span className="u4-ell u4-grow">{b.title}</span>
                {b.audience === "private" && <span className="bl-private" title="Private work product">Private</span>}
              </button>
              {open && (
                <ul className="u4-plain">
                  {/* The newest first: the one in use. */}
                  {[...b.editions].reverse().map((e) => (
                    <li key={e.id}>
                      <ListRow
                        className="u4-tree-item u4-tree-edition"
                        selected={selected === e.id}
                        title={<span className="num">Edition {e.number}</span>}
                        secondary={<span className="num">{leaves(e.leaf_count)}</span>}
                        trailing={<EditionState plain frozen={e.frozen} />}
                        onClick={() => onSelect(e.id)}
                        {...rowMenu.bind(() => editionMenu(e, b))}
                      />
                    </li>
                  ))}
                  {b.editions.length === 0 && (
                    <li className="u4-tree-none">
                      <span className="muted">No editions yet</span>
                      <Button
                        size="small"
                        type="link"
                        icon={<PlusOutlined />}
                        loading={building === b.id}
                        onClick={() => onBuildFirst(b.id)}
                        aria-label={`Build first edition of ${b.title}`}
                      >
                        Build first edition
                      </Button>
                    </li>
                  )}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
      {rowMenu.menu}
    </>
  );
}
