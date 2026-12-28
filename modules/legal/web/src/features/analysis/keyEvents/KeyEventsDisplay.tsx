import { Checkbox } from "antd";
import { DisplayGroup, DisplayMenu } from "@caseorg/core-web/features/chronology/viewBar";
import { CompareCases } from "../AnalysisLayout";
import { DEFAULT_LINKS, LINK_KINDS, type LinkKind } from "./api";
import { COLUMNS, type ColumnKey } from "./columns";

interface Props {
  links: LinkKind[];
  onLinks: (links: LinkKind[]) => void;
  columns: ColumnKey[];
  onColumns: (keys: ColumnKey[]) => void;
  comparing: boolean;
}

/** Display: what joins two events, the columns, and compared cases. */
export function KeyEventsDisplay({ links, onLinks, columns, onColumns, comparing }: Props) {
  const joinedAsUsual = links.length === DEFAULT_LINKS.length && DEFAULT_LINKS.every((l) => links.includes(l));
  return (
    <DisplayMenu on={!joinedAsUsual || comparing}>
      <DisplayGroup title="Events are joined by">
        {LINK_KINDS.map((l) => {
          const on = links.includes(l.value);
          return (
            <div key={l.value}>
              <Checkbox checked={on} disabled={on && links.length === 1} title={l.help}
                onChange={(e) => onLinks(LINK_KINDS.map((k) => k.value).filter((v) => (v === l.value ? e.target.checked : links.includes(v))))}>
                {l.label}
              </Checkbox>
              {l.value === "participants" && <p className="vb-note ke-join-note">{l.help}</p>}
            </div>
          );
        })}
      </DisplayGroup>
      <DisplayGroup title="Columns">
        <Checkbox.Group aria-label="Columns" value={columns} options={COLUMNS.map((c) => ({ value: c.key, label: c.label }))}
          onChange={(keys) => onColumns(COLUMNS.map((c) => c.key).filter((k) => keys.includes(k)))} />
      </DisplayGroup>
      <DisplayGroup title="Compare with cases" note="Kept when you open another analysis view.">
        <CompareCases />
      </DisplayGroup>
    </DisplayMenu>
  );
}
