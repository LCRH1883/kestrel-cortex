import { PlusOutlined } from "@ant-design/icons";
import { Button, Skeleton } from "antd";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { ROLE_OPTIONS, STATUS_LABEL, type CaseParty } from "./api";

const SIDE_LABEL: Record<string, string> = { ours: "Our side", opposing: "Opposing", neutral: "Neutral" };

/** Centre of the Parties section: parties by role, in title order. Selecting one opens it on the right. */
export function PartiesSection({
  parties,
  loading,
  selectedId,
  onSelect,
  onAdd,
}: {
  parties: CaseParty[] | undefined;
  loading: boolean;
  selectedId?: number;
  onSelect: (id: number) => void;
  onAdd: (role?: string) => void;
}) {
  const list = parties ?? [];
  const groups = ROLE_OPTIONS.map((r) => ({
    ...r,
    rows: list
      .filter((x) => x.role === r.value)
      .sort((a, b) => Number(a.status === "removed") - Number(b.status === "removed") || a.order - b.order),
  })).filter((g) => g.rows.length > 0);

  return (
    <>
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
        <h1 className="case-title">Parties</h1>
        <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => onAdd()}>
          Add party
        </Button>
      </div>
      <p className="case-sub">
        Parties to the claim, in the order they appear in the title. Parties added before anything is filed show as
        Proposed until a filed pleading names them.
      </p>
      {loading && <Skeleton active />}
      {!loading && list.length === 0 && (
        <div className="case-starts">
          <button type="button" className="case-start" onClick={() => onAdd("plaintiff")}>
            <div className="case-start-title">Add a plaintiff</div>
            <div className="case-start-text">The person or organization bringing the claim.</div>
          </button>
          <button type="button" className="case-start" onClick={() => onAdd("defendant")}>
            <div className="case-start-title">Add a defendant</div>
            <div className="case-start-text">The person or organization the claim is against.</div>
          </button>
        </div>
      )}
      {groups.map((g) => (
        <PanelSection
          key={g.value}
          title={g.group}
          count={g.rows.length}
          extra={
            <Button size="small" type="text" icon={<PlusOutlined />} aria-label={`Add ${g.label.toLowerCase()}`} onClick={() => onAdd(g.value)} />
          }
        >
          {g.rows.map((x) => (
            <ListRow
              key={x.id}
              selected={x.id === selectedId}
              title={<span style={x.status === "removed" ? { textDecoration: "line-through" } : undefined}>{x.name}</span>}
              meta={[x.kind === "organization" ? "Organization" : "Person", SIDE_LABEL[x.side]].join(" · ")}
              trailing={STATUS_LABEL[x.status]}
              onClick={() => onSelect(x.id)}
            />
          ))}
        </PanelSection>
      ))}
    </>
  );
}
