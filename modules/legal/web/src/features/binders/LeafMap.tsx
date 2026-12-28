import { BookOutlined, LockOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { useMutation } from "@tanstack/react-query";
import { App, Button, Popconfirm, Table, Tooltip } from "antd";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { useEditionRefresh } from "./binderParts";
import { selectableRow, withMenu } from "./rows";
import { LEAF_KIND_LABEL, readerUrl, type EditionDetail, type IndexRow } from "./types";

/** Centre: the edition's leaf map as a dense table. */
export function LeafMap({
  code,
  edition,
  selected,
  onSelect,
  menuFor,
}: {
  code: string;
  edition: EditionDetail;
  selected: number | null;
  onSelect: (leafId: number) => void;
  /** The context menu of one leaf (right-click, ContextMenu key or Shift+F10 on the row). */
  menuFor: (r: IndexRow) => ContextMenuItem[];
}) {
  const rowMenu = useContextMenuAt();
  return (
    <>
      <Table<IndexRow>
        className="u4-table"
        size="small"
        rowKey="leaf_id"
        dataSource={edition.leaves}
        pagination={edition.leaves.length > 100 ? { pageSize: 100, size: "small" } : false}
        aria-label={`Leaf map of edition ${edition.number}`}
        locale={{ emptyText: edition.frozen ? "No leaves." : "No leaves yet. Map them in the right panel (Add)." }}
        rowClassName={(r) => (r.kind === "source" ? "" : "bl-sheet")}
        onRow={(r) => withMenu(selectableRow(r.leaf_id === selected, () => onSelect(r.leaf_id)), rowMenu.bind(() => menuFor(r)))}
        columns={[
          { title: "Vol", dataIndex: "volume", className: "num", width: 46 },
          { title: "Tab", dataIndex: "tab", className: "num", width: 46 },
          { title: "Leaf", dataIndex: "leaf", className: "num bl-leaf", width: 56 },
          {
            title: "Printed",
            dataIndex: "printed_label",
            className: "num",
            width: 72,
            // Also in the leaf's details; it steps aside first when the window is narrow.
            responsive: ["xl"],
            render: (v: string) => v || <span className="muted">–</span>,
          },
          {
            title: "Source",
            key: "source",
            width: 108,
            ellipsis: true,
            render: (_, r) =>
              r.evidence_label ? (
                <>
                  {r.sharing_problem && (
                    <Tooltip title={`${r.sharing_problem} Freezing is refused until it is cleared or the leaf removed.`}>
                      <span className="bl-warn" aria-label={`Not cleared: ${r.sharing_problem}`}>
                        <WarningOutlined />{" "}
                      </span>
                    </Tooltip>
                  )}
                  <RefLink to={readerUrl(code, r.evidence_label, r.version, r.source_page)} title="Open this page in the reader">
                    <span className="mono">
                      {r.evidence_label} v{r.version}
                    </span>
                  </RefLink>
                  {r.alias && <div className="mono bl-alias">{r.alias}</div>}
                </>
              ) : r.available ? (
                <span className="muted">–</span>
              ) : (
                <span className="bl-warn">Not available here</span>
              ),
          },
          {
            title: "Page",
            dataIndex: "source_page",
            className: "num",
            width: 54,
            responsive: ["xl"],
            render: (v: number | null, r) =>
              v == null ? (
                <span className="muted">–</span>
              ) : r.evidence_label ? (
                <RefLink to={readerUrl(code, r.evidence_label, r.version, v)} title="Open this page in the reader">
                  {v}
                </RefLink>
              ) : (
                v
              ),
          },
          {
            title: "Document",
            key: "title",
            ellipsis: true,
            render: (_, r) =>
              r.kind === "source" ? (
                <>
                  {r.title && r.evidence_label ? (
                    <RefLink to={evidenceUrl(code, r.evidence_label)} title="Open the evidence details">
                      {r.title}
                    </RefLink>
                  ) : (
                    r.title
                  )}
                  {r.note && <span className="muted"> · {r.note}</span>}
                </>
              ) : (
                <span className="muted">
                  {LEAF_KIND_LABEL[r.kind]}
                  {r.note ? ` · ${r.note}` : ""}
                </span>
              ),
          },
        ]}
      />
      {rowMenu.menu}
    </>
  );
}

/** Right: one leaf of the shown edition. */
export function LeafDetails({
  code,
  edition,
  leaf,
  onFindElsewhere,
  onRemoved,
}: {
  code: string;
  edition: EditionDetail;
  leaf: IndexRow;
  onFindElsewhere: (q: string) => void;
  onRemoved: () => void;
}) {
  const navigate = useNavigate();
  const { message } = App.useApp();
  const refresh = useEditionRefresh(code, edition.id);
  const remove = useMutation({
    mutationFn: () => api(`proceedings/${code}/binder-editions/${edition.id}/leaves/${leaf.leaf_id}`, { method: "DELETE" }),
    onSuccess: () => {
      refresh();
      onRemoved();
    },
    onError: (e) => message.error(String((e as Error).message)),
  });

  return (
    <>
      <ItemHead
        meta={`${edition.binder.title}, edition ${edition.number}`}
        title={`Leaf ${leaf.leaf}`}
        actions={<>
          {leaf.evidence_label && (
            <Button type="primary" icon={<BookOutlined />} onClick={() => navigate(readerUrl(code, leaf.evidence_label!, leaf.version, leaf.source_page))}>
              Open this page
            </Button>
          )}
          {leaf.evidence_label && leaf.source_page != null && (
            <Button title="Find this page in other binders" onClick={() => onFindElsewhere(`${leaf.evidence_label} p ${leaf.source_page}`)}>
              Find elsewhere
            </Button>
          )}
          {!edition.frozen && (
            <Popconfirm title={`Remove leaf ${leaf.leaf}?`} okText="Remove" okButtonProps={{ danger: true }} onConfirm={() => remove.mutate()}>
              <Button danger loading={remove.isPending} aria-label={`Remove volume ${leaf.volume} leaf ${leaf.leaf}`}>
                Remove leaf
              </Button>
            </Popconfirm>
          )}
        </>}
      />
      <PanelSection title="Where it is on paper">
        <PropertyList>
          <Prop label="Volume"><span className="num">{leaf.volume}</span></Prop>
          <Prop label="Tab">{leaf.tab ? <span className="num">{leaf.tab}</span> : null}</Prop>
          <Prop label="Leaf"><span className="num">{leaf.leaf}</span></Prop>
          <Prop label="Printed page">{leaf.printed_label ? <span className="num">{leaf.printed_label}</span> : null}</Prop>
        </PropertyList>
      </PanelSection>
      <PanelSection title="What it is">
        <PropertyList>
          {leaf.kind !== "source" && <Prop label="Type">{LEAF_KIND_LABEL[leaf.kind]}</Prop>}
          {leaf.kind === "source" && (
            <>
              <Prop label="Document">
              {leaf.title && leaf.evidence_label ? (
                <RefLink to={evidenceUrl(code, leaf.evidence_label)} title="Open the evidence details">
                  {leaf.title}
                </RefLink>
              ) : (
                leaf.title || null
              )}
            </Prop>
              <Prop label="Source">
              {leaf.evidence_label ? (
                <RefLink to={readerUrl(code, leaf.evidence_label, leaf.version, leaf.source_page)} title="Open this page in the reader">
                  <span className="mono">
                    {leaf.evidence_label} v{leaf.version}
                  </span>
                </RefLink>
              ) : leaf.available ? null : (
                <span className="bl-warn">Not available in this case</span>
              )}
            </Prop>
            {leaf.alias && (
              <Prop label="Case label">
                {leaf.evidence_label ? (
                  <RefLink to={readerUrl(code, leaf.evidence_label, leaf.version, leaf.source_page)} title="Open this page in the reader">
                    <span className="mono">{leaf.alias}</span>
                  </RefLink>
                ) : (
                  <span className="mono">{leaf.alias}</span>
                )}
              </Prop>
            )}
              <Prop label="PDF page">
              {leaf.source_page != null && leaf.evidence_label ? (
                <RefLink to={readerUrl(code, leaf.evidence_label, leaf.version, leaf.source_page)} title="Open this page in the reader">
                  <span className="mono">{leaf.source_page}</span>
                </RefLink>
              ) : leaf.source_page != null ? (
                <span className="mono">{leaf.source_page}</span>
              ) : null}
            </Prop>
            </>
          )}
          <Prop label="Note">{leaf.note || null}</Prop>
        </PropertyList>
        {edition.frozen && (
          <p className="bl-frozen-note"><LockOutlined aria-hidden /> This edition is frozen, so its leaf numbers never move. Make changes in a new edition.</p>
        )}
      </PanelSection>
    </>
  );
}
