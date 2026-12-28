import { PlusOutlined, SearchOutlined, DisplayIcon } from "@caseorg/ui/icons";
import { Button, Checkbox, Input, Popover, Radio } from "antd";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { Toolbar } from "@caseorg/ui/shell/parts";
import type { SearchMode } from "./searchApi";
import { SearchFilterHelp } from "./SearchFilterHelp";
import { SearchOperatorHelp } from "./SearchOperatorHelp";
import { chosenPlace, toggleKinds, type KindRow } from "./searchKinds";
import { MODES, kindLabel } from "./searchWords";

export type SearchChange = Partial<{ q: string; mode: SearchMode; page: number; notes: boolean; kinds: string[] }>;

/** The row above the results: the words, what to show, the filters that can be typed, and the less used options. */
export function SearchBar({ q, mode, notes, kinds, rows, total, onChange }: {
  q: string;
  mode: SearchMode;
  notes: boolean;
  kinds: string[];
  /** Every type with its count, for the Type menu. */
  rows: KindRow[];
  /** All results of every type; undefined while unknown. */
  total?: string;
  onChange: (next: SearchChange) => void;
}) {
  const [words, setWords] = useState(q);
  useEffect(() => setWords(q), [q]);
  const place = chosenPlace(kinds, rows);
  const counted = (row: KindRow) => (total === undefined ? row.label : `${row.label} ${row.count}`);
  const way = MODES.find((m) => m.key === mode)!;
  const changed = [mode === "auto" ? null : way.label, notes ? null : "no private notes"].filter(Boolean).join(", ");

  return (
    <Toolbar>
      <Input
        className="srch-box"
        variant="filled"
        prefix={<SearchOutlined aria-hidden />}
        allowClear
        value={words}
        aria-label="Search words"
        placeholder="Search this case"
        onChange={(e) => {
          setWords(e.target.value);
          if (!e.target.value && q) onChange({ q: "", page: 1 });
        }}
        onPressEnter={() => words.trim() !== q.trim() && onChange({ q: words.trim(), page: 1 })}
      />
      <PickMenu
        label="Type"
        outlined
        value={place}
        options={[
          { value: "", label: total === undefined ? "All" : `All ${total}` },
          ...rows.map((r) => ({ value: r.key, label: counted(r) })),
          ...(place === "several"
            ? [{ value: "several", label: kinds.length === 1 ? kindLabel(kinds[0]) : "Several" }]
            : []),
        ]}
        onChange={(key) => {
          if (key === "several") return;
          onChange({ kinds: rows.find((r) => r.key === key)?.kinds ?? [], page: 1 });
        }}
      />
      <Popover trigger="click" placement="bottomLeft" title="Filters you can type" content={<div className="srch-pop"><SearchFilterHelp /></div>}>
        <Button type="dashed" shape="round" icon={<PlusOutlined />}>Filter</Button>
      </Popover>
      <span className="srch-gap" />
      <Popover
        trigger="click"
        placement="bottomRight"
        content={
          <div className="srch-pop srch-options">
            <h2>How to match</h2>
            <Radio.Group
              className="srch-modes"
              value={mode}
              onChange={(e) => onChange({ mode: e.target.value as SearchMode, page: 1 })}
              aria-label="How to match"
            >
              {MODES.map((m) => <Radio key={m.key} value={m.key}>{m.label}</Radio>)}
            </Radio.Group>
            <p className="srch-hint">{way.hint}</p>
            {(mode === "semantic" || mode === "hybrid") && (
              <p className="srch-hint"><Link to="/settings/meaning-search">Set up meaning search</Link></p>
            )}
            <Checkbox checked={notes} onChange={(e) => onChange({ notes: e.target.checked, page: 1 })}>
              Include private notes
            </Checkbox>
            <details className="srch-more">
              <summary>Several types at once</summary>
              <div className="srch-kinds" role="group" aria-label="Show only">
                {rows.map((row) => (
                  <Checkbox
                    key={row.key}
                    checked={kinds.length > 0 && row.checked}
                    onChange={(e) => onChange({ kinds: toggleKinds(kinds, row, e.target.checked), page: 1 })}
                  >
                    {row.label}
                  </Checkbox>
                ))}
              </div>
            </details>
            <details className="srch-more">
              <summary>Combining words</summary>
              <SearchOperatorHelp />
            </details>
          </div>
        }
      >
        <Button type="text" icon={<DisplayIcon />} title={changed ? `In use: ${changed}` : undefined}>
          <span>More options{changed && <span className="srch-changed">: {changed}</span>}</span>
        </Button>
      </Popover>
    </Toolbar>
  );
}
