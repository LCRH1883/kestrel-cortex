import { SearchOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import { useState, type ReactNode } from "react";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import type { SidePanel } from "@caseorg/ui/shell/Workspace";

export interface LeftPart {
  key: string;
  label: string;
  children: ReactNode;
}

/**
 * The reader's left panel: one heading that says what is listed ("Pages ⌄") and changes it, and Find beside it.
 * A part that was opened stays mounted, so a search or a half-typed bookmark is still there on the way back.
 */
export function useReaderLeft() {
  const [chosen, setChosen] = useState<string>();
  const [opened, setOpened] = useState<string[]>([]);
  /** Counts presses of Find: each opens the panel and puts the cursor in the box. */
  const [findAsked, setFindAsked] = useState(0);

  function choose(key: string) {
    setChosen(key);
    setOpened((was) => (was.includes(key) ? was : [...was, key]));
  }
  function find() {
    choose("find");
    setFindAsked((n) => n + 1);
  }

  function panel(parts: LeftPart[]): SidePanel {
    const active = parts.find((p) => p.key === chosen) ?? parts[0];
    const canFind = parts.some((p) => p.key === "find");
    return {
      label: "Pages and passages",
      title: parts.length > 1
        ? <PickMenu label="List" hideLabel value={active.key} onChange={(key) => (key === "find" ? find() : choose(key))}
            options={parts.map((p) => ({ value: p.key, label: p.label }))} />
        : active?.label,
      extra: canFind && (
        <Button type="text" size="small" icon={<SearchOutlined />} aria-label="Find in pages" title="Find in pages"
          aria-pressed={active.key === "find"} onClick={find} />
      ),
      content: parts.filter((p) => p === active || opened.includes(p.key))
        .map((p) => <div key={p.key} hidden={p !== active}>{p.children}</div>),
    };
  }
  return { panel, find, findAsked };
}
