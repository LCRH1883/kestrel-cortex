import { treeRows } from "@caseorg/ui/lists/order";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { useParams } from "react-router-dom";
import { DownOutlined, RightOutlined } from "@caseorg/ui/icons";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import { Button, Table } from "antd";
import type { ColumnsType, TableProps } from "antd/es/table";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { withMenu } from "../../claims/menuKit";
import { claimSidesText, type Direction, type ElementRow, type LinkRow, type MatrixClaim } from "../api";
import type { Mode } from "./Inspector";
import { Authorities, ClaimPositions, None, Paper, PropositionPositions, RowGaps, UseList } from "./matrixCells";
import { columnsThatFit, type MatrixColumn } from "./matrixWords";
import { useMatrixRowMenu } from "./useMatrixRowMenu";
import "./matrix.css";

export type Selection = { kind: "claim" } | { kind: "element"; id: number } | { kind: "proposition"; localId: string };

type Row =
  | { key: string; kind: "claim"; claim: MatrixClaim; children?: never }
  | { key: string; kind: "element"; element: ElementRow; depth: number; children?: Row[] }
  | { key: string; kind: "group"; label: string; children?: Row[] }
  | { key: string; kind: "prop"; link: LinkRow; children?: never };

type ExpandIcon = NonNullable<NonNullable<TableProps<Row>["components"]>["ExpandIcon"]>;

interface Props {
  claim: MatrixClaim;
  hasBinders: boolean;
  selected: Selection;
  onSelect: (s: Selection) => void;
  /** Party whose propositions are emphasised; others are dimmed, never hidden. */
  emphasis?: number;
  /** A row menu asked for one of the inspector's forms on that row. */
  onAsk?: (s: Selection, mode: Mode) => void;
}

function elementTree(elements: ElementRow[], parent: number | null, propRows: (e: ElementRow) => Row[], depth = 0): Row[] {
  return elements
    .filter((e) => e.parent_id === parent)
    .map((e) => {
      const children = [...elementTree(elements, e.id, propRows, depth + 1), ...propRows(e)];
      return { key: `e${e.id}`, kind: "element" as const, element: e, depth, children: children.length ? children : undefined };
    });
}

function rowsFor(claim: MatrixClaim): Row[] {
  const propRows = (links: LinkRow[], prefix: string): Row[] =>
    links.map((l) => ({ key: `${prefix}l${l.link_id}`, kind: "prop" as const, link: l }));
  const rows: Row[] = [{ key: "claim", kind: "claim", claim }];
  rows.push(...elementTree(claim.elements, null, (e) => propRows(e.propositions, `e${e.id}`)));
  if (claim.propositions.length) {
    rows.push({ key: "loose", kind: "group", label: "Linked to the claim as a whole", children: propRows(claim.propositions, "c") });
  }
  return rows;
}

const short = (p: ProceedingParty | null | undefined) => (p ? p.short_name || p.name : "");
const selectionOf = (r: Row): Selection | null =>
  r.kind === "claim"
    ? { kind: "claim" }
    : r.kind === "element"
      ? { kind: "element", id: r.element.id }
      : r.kind === "prop"
        ? { kind: "proposition", localId: r.link.proposition.local_id }
        : null;

const REVIEW: Record<string, string> = { reviewed: "Reviewed", rejected: "Rejected", proposed: "Proposed" };

/** The first cell of a row that runs across the whole table: what has to be shown, then its law, gaps and review. */
function ElementCell({ code, element: e, depth }: { code: string; element: ElementRow; depth: number }) {
  return (
    <span className={`mx-element${depth ? " is-sub" : ""}`}>
      <span className="an-kind">To prove</span>
      <b>{e.label}</b>
      <span className="mx-element-end">
        <RowGaps gaps={e.gaps} />
        {e.authorities.length > 0 && <Authorities code={code} uses={e.authorities} />}
        {e.jurisdiction && <span className="cl-meta">{e.jurisdiction}</span>}
        {e.burden_party && <span className="cl-meta">{short(e.burden_party)} must prove it</span>}
        <span className="cl-meta">{REVIEW[e.review_status] ?? e.review_status}</span>
      </span>
    </span>
  );
}

function PropositionCell({ code, claim, link }: { code: string; claim: string; link: LinkRow }) {
  const p = link.proposition;
  const enc = encodeURIComponent;
  const facts = [
    link.role_label,
    p.advanced_by && `${short(p.advanced_by)}'s version`,
    p.dispute_label,
    p.review_status !== "reviewed" && (p.review_status === "rejected" ? "rejected" : "not reviewed"),
  ].filter(Boolean).join(" · ");
  return (
    <div className="an-issue">
      <span className="mx-id">
        <RefLink to={`/c/${code}/analysis/matrix?claim=${enc(claim)}&proposition=${enc(p.local_id)}`}>
          <span className="id">{p.local_id}</span>
        </RefLink>
      </span>
      <span className="mx-text">{p.text}</span>
      <span className="cl-meta">{facts}</span>
      <RowGaps gaps={p.gaps} />
    </div>
  );
}

/** Shows or hides the propositions under an element. Rows with nothing under them have no button. */
const Fold: ExpandIcon = ({ expanded, expandable, onClick }) =>
  expandable ? (
    <button type="button" className="mx-fold" aria-expanded={expanded}
      aria-label={expanded ? "Hide what is under this" : "Show what is under this"}
      onClick={(e) => {
        e.stopPropagation();
        onClick(e);
      }}>
      {expanded ? <DownOutlined aria-hidden /> : <RightOutlined aria-hidden />}
    </button>
  ) : null;

export function IssueMatrix({ claim, hasBinders, selected, onSelect, emphasis, onAsk }: Props) {
  const { code = "" } = useParams();
  const { itemsFor, dialog } = useMatrixRowMenu(code, claim, onSelect, onAsk);
  const { bind, menu } = useContextMenuAt();
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    if (!box.current) return;
    const watch = new ResizeObserver(([e]) => setWidth(Math.round(e.contentRect.width)));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);

  const data = useMemo(() => rowsFor(claim), [claim]);
  const tools = useListTools<Row>(data, {
    "Issue / element / proposition": r => {
      if (r.kind === "group") return r.label;
      if (r.kind === "claim") return r.claim.local_id;
      if (r.kind === "element") return r.element.label;
      return [r.link.proposition.local_id, r.link.proposition.text].join(" ");
    },
    Kind: r => r.kind === "prop" ? "Proposition" : r.kind,
    Role: r => r.kind === "prop" ? r.link.role_label : null,
  }, "issues and propositions", treeRows);
  const expanded = useMemo(() => {
    const keys: string[] = [];
    const walk = (rows: Row[]) =>
      rows.forEach((r) => {
        if ("children" in r && r.children) {
          keys.push(r.key);
          walk(r.children);
        }
      });
    walk(data);
    return keys;
  }, [data]);

  const isSelected = (r: Row) =>
    (r.kind === "claim" && selected.kind === "claim") ||
    (r.kind === "element" && selected.kind === "element" && selected.id === r.element.id) ||
    (r.kind === "prop" && selected.kind === "proposition" && selected.localId === r.link.proposition.local_id);

  const includesSelection = (rows: Row[]): boolean =>
    rows.some(row => isSelected(row) || (!!row.children && includesSelection(row.children)));
  const hidden = tools.active && includesSelection(data) && !includesSelection(tools.rows);

  const fits = columnsThatFit(width);
  const across = (r: Row) => r.kind === "element" || r.kind === "group";
  const evidenceOf = (r: Row) => (r.kind === "claim" ? r.claim : r.kind === "prop" ? r.link.proposition : null);
  const uses = (title: string, dir: Direction, w: number): ColumnsType<Row>[number] => ({
    title,
    key: dir,
    width: w,
    render: (_, r) => {
      const of = evidenceOf(r);
      return of && <UseList groups={of.evidence} counts={of.counts} dir={dir} />;
    },
  });
  const rest: ColumnsType<Row> = [
    {
      title: "What each side says",
      key: "says",
      width: 150,
      render: (_, r) =>
        r.kind === "claim" ? <ClaimPositions brief code={code} pleaded={claim.register_pleaded} positions={claim.positions} />
          : r.kind === "prop" ? <PropositionPositions positions={r.link.proposition.positions} /> : null,
    },
    uses("Supports", "supports", 78),
    uses("Contradicts", "contradicts", 88),
    uses("Context", "context", 70),
    {
      title: "Authorities",
      key: "law",
      width: 84,
      // A proposition's law is its element's, shown on that row.
      render: (_, r) => r.kind === "claim" && claim.authorities.length
        ? <Authorities code={code} uses={claim.authorities} /> : <None />,
    },
    {
      title: "Binder",
      key: "paper",
      width: 62,
      render: (_, r) => {
        const of = evidenceOf(r);
        return of && <Paper groups={of.evidence} hasBinders={hasBinders} missing={of.gaps.some((g) => g.code === "no_paper")} />;
      },
    },
  ];
  const shown = rest.filter((c) => fits.has(c.key as MatrixColumn));
  const columns: ColumnsType<Row> = [
    {
      title: <span className="mx-first">What is claimed {tools.controls}</span>,
      key: "issue",
      onCell: (r) => (across(r) ? { colSpan: shown.length + 1 } : {}),
      render: (_, r) => {
        if (r.kind === "claim")
          return (
            <div className="an-issue">
              <span className="mx-id">
                <RefLink to={claimUrl(code, claim.local_id)} title="Open the claim"><span className="id">{claim.local_id}</span></RefLink>
              </span>
              <span className="mx-text">The claim as a whole</span>
              {claimSidesText(claim, short) && <span className="cl-meta">{claimSidesText(claim, short)}</span>}
              <RowGaps gaps={claim.gaps} />
            </div>
          );
        if (r.kind === "group") return <span className="mx-element"><b>{r.label}</b></span>;
        if (r.kind === "element") return <ElementCell code={code} element={r.element} depth={r.depth} />;
        return <PropositionCell code={code} claim={claim.local_id} link={r.link} />;
      },
    },
    ...shown.map((c) => ({ ...c, onCell: (r: Row) => (across(r) ? { colSpan: 0 } : {}) })),
  ];

  return (
    <div ref={box} className="mx-box">
      {menu}
      {dialog}
      {hidden && <div role="status" className="mx-hidden">
        The selected {selected.kind} is hidden by the current filters.
        <Button type="link" size="small" onClick={tools.clearFilters}>Clear filters</Button>
      </div>}
      <Table<Row>
        className="an-matrix"
        size="small"
        sticky
        components={{ ExpandIcon: Fold }}
        tableLayout="fixed"
        pagination={false}
        rowKey="key"
        columns={columns}
        dataSource={tools.rows}
        expandable={{
          defaultExpandedRowKeys: expanded,
          indentSize: 0,
        }}
        rowClassName={(r) =>
          [
            isSelected(r) ? "an-selected" : "",
            r.kind === "prop" && emphasis !== undefined && r.link.proposition.advanced_by?.id !== emphasis ? "an-dim" : "",
            across(r) ? "an-group-row" : "",
          ].join(" ")
        }
        onRow={(r) =>
          withMenu(
            {
              onClick: () => {
                const sel = selectionOf(r);
                if (sel) onSelect(sel);
              },
              onKeyDown: (e: React.KeyboardEvent<HTMLElement>) => {
                if (e.key === "Enter" && e.target === e.currentTarget) e.currentTarget.click();
              },
              tabIndex: r.kind === "group" ? undefined : 0,
              "aria-selected": isSelected(r),
            },
            bind(() => {
              const sel = selectionOf(r);
              return sel ? itemsFor(sel) : [];
            }),
          )
        }
      />
    </div>
  );
}
